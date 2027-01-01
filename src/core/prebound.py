"""Complete source traversal. Bindings live for one verification only."""
from dataclasses import replace

from src.core.local_proof import Inconclusive, Meter, _source_rules
from src.core.reference import ReplayError


def reachable(world, meter):
    # None disables projection. Every binding, including statically dead ones,
    # is checked at every state. Test invariants before merging successors.
    yes, no = set(), set()
    for p in world.task["goal"]:
        (no if p.negated else yes).add(world._fact(p, {}))
    if yes <= world.initial and no.isdisjoint(world.initial):
        return True
    # Only changes to these roles can change Interpreter._invariants.
    roles = {"on", "in", "holding", "reachable", "hand_free", "open", "closed",
             "empty", "full", "clean", "dirty"}
    rules = tuple((r, any(n in roles for n, _ in r.add | r.delete))
                  for r in _source_rules(world, None, meter))
    stack, seen = [world.initial], {world.initial}
    while stack:
        state = stack.pop()
        for rule, check_roles in rules:
            meter.charge()
            if rule.yes <= state and state.isdisjoint(rule.no):
                nxt = (state - rule.delete) | rule.add
                if check_roles:
                    world._invariants(nxt)
                if nxt not in seen:
                    if yes <= nxt and no.isdisjoint(nxt):
                        return True
                    seen.add(nxt)
                    stack.append(nxt)
    return False


def verify_bound(ref, result, limit, obs):
    """Call only on exhaustion. A partial traversal cannot certify absence."""
    meter = Meter(max(0, limit - obs.dfs_checks - obs.build_checks - obs.proof_checks))
    try:
        found = reachable(ref.interpreter(), meter)
        return replace(result, status="false_negative" if found else "unsolvable")
    except Inconclusive:
        return replace(result, status="verification_limit")
    except ReplayError as exc:
        return replace(result, status="rejected", reason=str(exc))
    finally:
        obs.dfs_checks += meter.spent
