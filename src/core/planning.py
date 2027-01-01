"""Search is a proposal. Acceptance always uses a separately frozen reference."""
from dataclasses import replace
from time import perf_counter

from src.core.pddl_generator import generate_domain, generate_problem
from src.core.reference import Reference, ReplayError
from src.core.search import Result, search


def plan_checked(reference: Reference, candidate, *, verification_limit=200000, **budgets):
    start = perf_counter()
    task = reference.task()
    result = Result("invalid")
    try:
        domain = generate_domain(candidate)
        problem = generate_problem(candidate, task["name"], "lcos-r", task["objects"],
                                   task["init"], task["goal"])
        result = search(domain, problem, **budgets)
        result = verify_result(reference, result, verification_limit)
    except (KeyError, ValueError, TypeError, IndexError) as exc:
        result = replace(result, status="invalid", reason=str(exc))
    return replace(result, elapsed_ms=(perf_counter() - start) * 1000)


def verify_result(reference, result, verification_limit=200000, *, observation=None):
    """Default acceptance gate, including the complete DFS fallback for P2."""
    try:
        if result.status == "solved":
            reference.interpreter().replay(result.plan)
            result = replace(result, status="verified")
        elif result.status == "exhausted":
            world = reference.interpreter()
            try:
                answer = world.reachability(verification_limit)
            finally:
                if observation is not None:
                    observation.dfs_checks += world.reachability_checks
            verdict = {"reachable": "false_negative", "unreachable": "unsolvable",
                       "unknown": "verification_limit"}[answer]
            result = replace(result, status=verdict)
    except ReplayError as exc:
        result = replace(result, status="rejected", reason=str(exc))
    return result
