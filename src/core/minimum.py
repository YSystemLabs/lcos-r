"""Optional, source-only shortest-plan confirmation for unit-cost actions."""
from collections import deque
from dataclasses import replace
from time import perf_counter

from src.core.local_proof import Inconclusive, Meter
from src.core.reference import Interpreter, ReplayError


def _shorter(scope, bound, meter, obs):
    """Exhaust only depths strictly below bound on the over-approximating source scope."""
    rules = sorted(scope.rules, key=lambda r: (r.name, r.args))
    queue = deque([(scope.initial, ())])
    seen = {scope.initial}
    while queue:
        state, path = queue.popleft()
        obs.proof_states += 1
        if scope.positive <= state and state.isdisjoint(scope.negative):
            return path
        if len(path) + 1 >= bound:
            continue
        for rule in rules:
            meter.charge()
            if rule.yes <= state and rule.no.isdisjoint(state):
                after = (state - rule.delete) | rule.add
                if after not in seen:
                    seen.add(after)
                    step = f"{rule.name}({', '.join(rule.args)})"
                    queue.append((after, path + (step,)))
    return None


def confirm_minimum(reference, support, result, limit, obs):
    """Call only after source replay accepts the candidate. Never infer a bound from a cap."""
    if not result.plan:
        obs.proof_status = "minimum_proved"
        return result
    remaining = max(0, limit - obs.dfs_checks - obs.build_checks - obs.proof_checks)
    meter = Meter(remaining)
    try:
        start = perf_counter()
        try:
            world = reference.interpreter()
            scope = support.extract(world, meter)
        finally:
            obs.build_ms += (perf_counter() - start) * 1000
            obs.build_checks += meter.spent
        obs.scope_objects = len(scope.objects)
        obs.proof_rules = len(scope.rules)
        built = meter.spent
        start = perf_counter()
        try:
            better = _shorter(scope, len(result.plan), meter, obs)
        finally:
            obs.check_ms += (perf_counter() - start) * 1000
            obs.proof_checks += meter.spent - built
        if better is None:
            obs.proof_status = "minimum_proved"
            return result
        # Projection can admit illegal paths. Rebuild the full interpreter from
        # authoritative records and require a legal witness of the lower bound.
        Interpreter(world.sig, world.task).replay(better)
        obs.primary_failure = obs.primary_failure or "nonminimal"
        obs.proof_status = "minimum_repaired"
        return replace(result, plan=better)
    except Inconclusive as exc:
        obs.proof_status = "minimum_limit"
        return replace(result, status="verification_limit", reason=str(exc), plan=())
    except ReplayError as exc:
        obs.proof_status = "minimum_inconclusive"
        return replace(result, status="uncertified", reason=str(exc), plan=())


def replay_projected_goal(reference, scope, depth, meter, obs):
    """Try to turn a refuted negative proof into a shortest legal witness.

    The scope contains a projection of every legal trajectory. Its first BFS
    solution is a lower bound only. Full source replay is mandatory.
    """
    start = perf_counter()
    before = meter.spent
    try:
        witness = _shorter(scope, depth + 1, meter, obs)
        if witness is None:
            return None
        world = reference.interpreter()
        Interpreter(world.sig, world.task).replay(witness)
        return witness
    except (ReplayError, Inconclusive):
        # Preserve the remaining independent DFS allowance.
        return None
    finally:
        obs.proof_checks += meter.spent - before
        obs.check_ms += (perf_counter() - start) * 1000
