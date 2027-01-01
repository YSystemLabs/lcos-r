"""In-process transfer of already checked negative evidence across model revisions."""
from collections import defaultdict
from dataclasses import dataclass, fields, replace
from time import perf_counter

from src.core.validation import base_name, require
from src.rewrite.proof import ProofSession


def _different(a, b):
    return {k for k in a.keys() | b.keys() if a.get(k) != b.get(k)}


def _impact(before, after):
    """None means no local transfer is allowed. Fail closed on new schema fields."""
    for field in fields(before):
        if field.name not in ("A_t", "C_t") and getattr(before, field.name) != getattr(after, field.name):
            return None
    changed = _different(before.A_t, after.A_t)
    for name in _different(before.C_t, after.C_t):
        for model in (before, after):
            if name in model.C_t:
                changed.update(model.C_t[name].actions)
    # In particular a new writer can affect a formerly static guard. Include
    # deletes, additions, both sides of retargeting and normalized aliases.
    return {base_name(m, p.name) for m in (before, after) for n in changed if n in m.A_t
            for p in m.A_t[n].effects}


@dataclass(frozen=True)
class Update:
    index: str
    carried: int
    dropped: int
    impact: tuple | None
    diff_ms: float
    index_ms: float


class _Revision(ProofSession):
    def __init__(self, source, strategy, previous):
        self._previous = previous
        self._strategy_update = strategy
        self._cache = {}
        self._watch = defaultdict(set)
        self._pending = set()
        super().__init__(source)
        self._previous = None  # do not retain the history of model snapshots

    def _make_index(self):
        # Called only after validation, private copy and fresh domain parsing.
        old = self._previous
        start = perf_counter()
        impact = None
        if old is not None and self._strategy_update != "flush":
            impact = _impact(old._source, self._source)
            if impact is not None:
                stale = set()
                for name in impact:
                    stale.update(old._watch.get(name, ()))
                for key, proof in old._cache.items():
                    if key not in stale:
                        self._store(key, proof)
                        self._pending.add(key)
        split = perf_counter()
        if self._strategy_update == "both" and impact is not None:
            index = old._index.revised(old._parsed[3], self._parsed[3])
            method = "unchanged" if index is old._index else "patch"
        else:
            index = super()._make_index()
            method = "rebuild"
        carried = len(self._cache)
        self.update = Update(method, carried, (len(old._cache) if old else 0) - carried,
                             None if impact is None else tuple(sorted(impact)),
                             (split - start) * 1000, (perf_counter() - split) * 1000)
        return index

    def _store(self, key, proof):
        # Keep the immutable evidence with its ORIGINAL version token.
        # Membership in this revision is justified by the checked transfer rule.
        self._cache[key] = proof
        for name, _ in proof.facts:
            self._watch[name].add(key)

    def _on_certified(self, ref, proof):
        self._store(ref.cache_key(), proof)

    def _find_evidence(self, key, obs):
        return key if key in self._cache else None

    def _verify(self, ref, problem, mode, result, limit, obs):
        if mode != "mapping" and result.status == "exhausted":
            key = self._find_evidence(ref.cache_key(), obs)
            if key is not None:
                obs.cache_hit = "cross" if key in self._pending else "same"
                self._pending.discard(key)
                obs.proof_status = "reused"
                return replace(result, status="unsolvable")
        return super()._verify(ref, problem, mode, result, limit, obs)


class VersionedPlanner:
    """Single-user experimental cache. Use a fresh planner for each independent stream."""

    _revision_type = _Revision

    def __init__(self, strategy="both"):
        require(strategy in ("flush", "keep", "both"), "unknown update strategy")
        self._strategy = strategy
        self._current = None

    def update(self, model):
        # If construction fails, no part of the prior revision has been mutated.
        new = self._revision_type(model, self._strategy, self._current)
        self._current = new
        return new.update

    def plan(self, task, **budgets):
        require(self._current is not None, "load a valid version first")
        return self._current.plan(task, **budgets)
