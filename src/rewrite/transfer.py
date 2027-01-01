"""Optional exact object-renaming inference over already certified evidence."""
from collections import defaultdict
from itertools import permutations
from time import perf_counter

from src.core.renaming import equivalent
from src.rewrite.versioned import VersionedPlanner, _Revision

MAX_OBJECTS = 32
MAX_LITERALS = 256
MAX_CANDIDATES = 16
MAX_PROPOSALS = 256


def partition(key):
    """Invariant filter. Equal local signatures are never sufficient evidence."""
    if len(key[0]) > MAX_OBJECTS or len(key[1]) + len(key[2]) > MAX_LITERALS:
        return None
    uses = {x: [] for x, _ in key[0]}
    for section, literals in enumerate(key[1:]):
        for name, args, sign in literals:
            for pos, x in enumerate(args):
                uses[x].append((section, name, sign, pos))
    groups = defaultdict(list)
    for x, typ in key[0]:
        groups[typ, tuple(sorted(uses[x]))].append(x)
    parts = sorted(groups.items())
    signature = tuple((label, len(xs)) for label, xs in parts)
    return signature, tuple(tuple(sorted(xs)) for _, xs in parts)


def proposals(left, right):
    """Lazily enumerate permutations within matching classes. Never pool n! tuples."""
    fixed = {}
    ambiguous = []
    for xs, ys in zip(left, right, strict=True):
        if len(xs) == 1:
            fixed[xs[0]] = ys[0]
        else:
            ambiguous.append((xs, ys))

    def assign(i):
        if i == len(ambiguous):
            yield fixed.copy()
            return
        xs, ys = ambiguous[i]
        for perm in permutations(ys):
            fixed.update(zip(xs, perm))
            yield from assign(i + 1)

    yield from assign(0)


class _TransferRevision(_Revision):
    def __init__(self, source, strategy, previous):
        self._buckets = defaultdict(list)
        super().__init__(source, strategy, previous)

    def _store(self, key, proof):
        super()._store(key, proof)
        # This is reached only after certification or a successful revision
        # check. No discarded proof can re-enter through a stale match index.
        data = partition(key)
        if data is not None:
            signature, parts = data
            self._buckets[signature].append((key, parts))

    def _mappings(self, old, key, source, target, obs):
        return proposals(source, target)

    def _find_evidence(self, key, obs):
        if key in self._cache:
            return key
        start = perf_counter()
        try:
            data = partition(key)
            if data is None:
                obs.match_limit = "size"
                return None
            signature, target = data
            for old, source in self._buckets.get(signature, ()):
                if obs.candidates >= MAX_CANDIDATES:
                    obs.match_limit = "candidates"
                    return None
                obs.candidates += 1
                for mapping in self._mappings(old, key, source, target, obs):
                    if obs.proposals >= MAX_PROPOSALS:
                        obs.match_limit = "proposals"
                        return None
                    obs.proposals += 1
                    if old in self._cache and equivalent(old, key, mapping, self._source.D_t):
                        # Use the old proof and this witness as an inference.
                        # Neither relabel a certificate nor cache a new copy.
                        obs.transfer_map = tuple(sorted(mapping.items()))
                        return old
                if obs.match_limit:
                    return None
            return None
        finally:
            obs.match_ms = (perf_counter() - start) * 1000


class TransferPlanner(VersionedPlanner):
    """Single-process experiment. Keep evidence and rebuild the planning index."""

    _revision_type = _TransferRevision

    def __init__(self):
        super().__init__("keep")
