"""Exploratory proposal order for symmetric tasks. Acceptance is unchanged."""
from math import factorial, prod

from src.rewrite.transfer import MAX_PROPOSALS, TransferPlanner, _TransferRevision, proposals

MAX_PARTIAL = 4096


def extend(old, new, left, right, obs):
    """Start near constrained objects, reject a branch when a literal is fully bound."""
    assigned, domains = {}, {}
    for xs, ys in zip(left, right, strict=True):
        if len(xs) == 1:
            assigned[xs[0]] = ys[0]
        else:
            domains.update((x, ys) for x in xs)
    remaining = set(domains)
    open_rows = [(group, name, args, sign, set(args) & remaining)
                 for group in (1, 2) for name, args, sign in old[group]]
    order = []
    while remaining:
        # The order depends on the old task alone. Candidate objects come
        # only from the corresponding class in the new task.
        ready_count = dict.fromkeys(remaining, 0)
        for row in open_rows:
            if len(row[-1]) == 1:
                ready_count[next(iter(row[-1]))] += 1
        x = min(remaining, key=lambda v: (-ready_count[v], len(domains[v]), v))
        remaining.remove(x)
        ready, later = [], []
        for group, name, args, sign, unbound in open_rows:
            unbound.discard(x)
            if not unbound:
                ready.append((group, name, args, sign))
            else:
                later.append((group, name, args, sign, unbound))
        order.append((x, ready))
        open_rows = later
    used = set(assigned.values())

    def visit(i):
        if i == len(order):
            yield assigned.copy()
            return
        x, ready = order[i]
        for y in domains[x]:
            if y in used:
                continue
            if obs.partial_checks >= MAX_PARTIAL:
                obs.match_limit = "partial"
                return
            obs.partial_checks += 1
            assigned[x] = y
            if all((p, tuple(assigned[a] for a in args), sign) in new[group]
                   for group, p, args, sign in ready):
                used.add(y)
                yield from visit(i + 1)
                used.remove(y)
            del assigned[x]
            if obs.match_limit:
                return

    yield from visit(0)


class _GuidedRevision(_TransferRevision):
    def _mappings(self, old, key, source, target, obs):
        if prod(factorial(len(xs)) for xs in source) <= MAX_PROPOSALS:
            return proposals(source, target)
        return extend(old, key, source, target, obs)


class GuidedTransferPlanner(TransferPlanner):
    """Experimental proposal pruning for large groups, same independent checker."""

    _revision_type = _GuidedRevision
