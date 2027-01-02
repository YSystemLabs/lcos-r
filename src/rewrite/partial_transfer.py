"""Opt-in proof reuse between tasks whose complete object domains may differ."""
from collections import defaultdict
from dataclasses import replace
from time import perf_counter

from src.core.local_proof import Inconclusive, Meter
from src.core.minimum import replay_projected_goal
from src.core.reference import ReplayError
from src.core.support import SourceSupport, corresponding, prove
from src.rewrite.guided_transfer import extend
from src.rewrite.locality import LocalSession
from src.rewrite.transfer import MAX_CANDIDATES, MAX_PROPOSALS, partition
from src.rewrite.versioned import _impact


class _Session(LocalSession):
    def __init__(self, model, previous, reuse):
        super().__init__(model, "indexed")
        self._support = SourceSupport(self._source)
        self._version = object()
        self._reuse = reuse
        self.repair_depth = None
        self._evidence = []
        self._buckets = defaultdict(list)
        if previous is not None and reuse:
            changed = _impact(previous._source, self._source)
            if changed is not None:
                for cert in previous._evidence:
                    if all(n not in changed for n, _ in cert.scope.facts):
                        self._store(cert, partition(cert.scope.key()))
        self.carried = len(self._evidence)

    def _store(self, cert, index):
        if index is not None:
            signature, parts = index
            self._buckets[signature].append((len(self._evidence), parts))
            self._evidence.append(cert)

    def _match(self, scope, key, index, obs):
        if index is None:
            obs.match_limit = "size"
            return False
        signature, target = index
        for slot, source in self._buckets.get(signature, ()):
            if obs.candidates >= MAX_CANDIDATES:
                obs.match_limit = "candidates"
                break
            obs.candidates += 1
            cert = self._evidence[slot]
            for mapping in extend(cert.scope.key(), key, source, target, obs):
                if obs.proposals >= MAX_PROPOSALS:
                    obs.match_limit = "proposals"
                    return False
                obs.proposals += 1
                if corresponding(cert.scope, scope, mapping, self._source.D_t):
                    obs.transfer_map = tuple(sorted(mapping.items()))
                    obs.evidence_slot = slot
                    obs.proof_states = len(cert.states)
                    obs.cache_hit = "same" if cert.version is self._version else "cross"
                    return True
            if obs.match_limit:
                break
        return False

    def _verify(self, ref, problem, mode, result, limit, obs):
        def remaining():
            return max(0, limit - obs.dfs_checks - obs.build_checks - obs.proof_checks)

        if result.status != "exhausted" or mode == "mapping":
            return super()._verify(ref, problem, mode, result, remaining(), obs)
        meter = Meter(remaining() // 2)
        scope = None
        try:
            start = perf_counter()
            try:
                scope = self._support.extract(ref.interpreter(), meter)
                obs.scope_objects = len(scope.objects)
                obs.proof_rules = len(scope.rules)
            finally:
                obs.build_checks = meter.spent
                obs.build_ms = (perf_counter() - start) * 1000
            if self._reuse:
                start = perf_counter()
                try:
                    key = scope.key()
                    index = partition(key)
                    if self._match(scope, key, index, obs):
                        obs.proof_status = "support_reused"
                        return replace(result, status="unsolvable")
                finally:
                    obs.match_ms = (perf_counter() - start) * 1000
            start = perf_counter()
            try:
                cert = prove(scope, self._version, meter)
            finally:
                obs.proof_checks = meter.spent - obs.build_checks
                obs.check_ms = (perf_counter() - start) * 1000
            obs.proof_states = len(cert.states)
            if self._reuse and index is not None:
                obs.evidence_slot = len(self._evidence)
                self._store(cert, index)
            obs.proof_status = "support_proved"
            return replace(result, status="unsolvable")
        except (Inconclusive, ReplayError) as exc:
            obs.proof_status = str(exc)
            if scope is not None and self.repair_depth is not None and str(exc) == "projected_goal":
                witness = replay_projected_goal(ref, scope, self.repair_depth, meter, obs)
                if witness is not None:
                    obs.primary_failure = "false_negative"
                    obs.proof_status = "witness_repaired"
                    return replace(result, status="verified", plan=witness)
            start = perf_counter()
            checked = super()._verify(ref, problem, mode, result, remaining(), obs)
            obs.fallback_ms = (perf_counter() - start) * 1000
            return checked


class PartialTransferPlanner:
    """Sequential, private evidence. Set reuse=False for a fresh local proof on each call."""

    def __init__(self, *, reuse=True):
        self._reuse = reuse
        self._current = None

    def update(self, model):
        new = _Session(model, self._current, self._reuse)
        self._current = new
        return new.carried

    def plan(self, task, **budgets):
        if self._current is None:
            raise ValueError("load a valid version first")
        return self._current.plan(task, **budgets)
