"""P1 signed relevance on a private planning view. Public IR stays intact.

A positive goal needs add effects, a negative one needs deletes. The same
rule applies recursively to every precondition, including lowered guards.
Do not ignore preconditions true at time zero: an action may undo them.
"""
from collections import defaultdict


class InvalidSlice(ValueError):
    pass


def apply(sigma, task):
    """Legacy P0 path has no task-local ground view. Never modify a signature."""
    return sigma, {"pass": 3, "skipped": True, "verified": False,
                   "reason": "Use PlannerSession for task-local selection."}


def _signed(positive, negative):
    for x in positive:
        yield True, x
    for x in negative:
        yield False, x


def _select(groups, goals):
    """Return indices only. An optimizer has no authority to edit a guard."""
    writers = defaultdict(list)
    for i, (_, _, add, delete) in enumerate(groups):
        for e in _signed(add, delete):
            writers[e].append(i)
    stack = list(goals)
    seen, keep = set(), set()
    while stack:
        demand = stack.pop()
        if demand in seen:
            continue
        seen.add(demand)
        for i in writers.get(demand, ()):
            if i not in keep:
                keep.add(i)
                stack.extend(_signed(*groups[i][:2]))
    return frozenset(keep)


def _certify(groups, goals, keep):
    """Independent direct scan. No omitted action may support a needed literal."""
    if not isinstance(keep, frozenset) or any(type(i) is not int or not 0 <= i < len(groups)
                                             for i in keep):
        raise InvalidSlice("invalid selection indices")
    pos = {atom for sign, atom in goals if sign}
    neg = {atom for sign, atom in goals if not sign}
    for i in keep:
        pos.update(groups[i][0])
        neg.update(groups[i][1])
    for i, (_, _, add, delete) in enumerate(groups):
        if i not in keep and (not pos.isdisjoint(add) or not neg.isdisjoint(delete)):
            raise InvalidSlice(f"omitted possible support at index {i}")


def _checked_indices(groups, goals):
    keep = _select(groups, goals)
    _certify(groups, goals, keep)
    return keep


def demand_actions(actions, choices, goal, forbidden):
    """Strong control: follow signed predicate symbols before loading instances."""
    eligible = [(n, row) for n, row in actions.items()
                if all(choices[t] for t in row[0].values())]
    groups = tuple(tuple(frozenset(n for n, _ in terms) for terms in row[1:])
                   for _, row in eligible)
    goals = tuple((sign, atom[0]) for sign, atom in _signed(goal, forbidden))
    keep = _checked_indices(groups, goals)
    return {name: row for i, (name, row) in enumerate(eligible) if i in keep}


def ground_slice(moves, goal, forbidden):
    """Filter whole bindings and preserve deterministic tie-breaking order."""
    groups = tuple(move[2:] for move in moves)
    keep = _checked_indices(groups, tuple(_signed(goal, forbidden)))
    return tuple(move for i, move in enumerate(moves) if i in keep)
