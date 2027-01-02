"""Prepared planners. P1/P1.5 use the default gate. P2 specializes only exhaustion."""
import json
from dataclasses import dataclass, field, replace
from time import perf_counter

from src.core import SemanticSignature
from src.core.pddl_generator import generate_domain, generate_problem
from src.core.planning import verify_result
from src.core.reference import Reference
from src.core.search import Result, ground_actions, parse_domain, parse_problem, search_grounded
from src.core.validation import require
from src.rewrite import pass3_object_pruning as relevance
from src.rewrite.engine import compile_verified


ARMS = ("mapping", "demand", "global", "slice", "full")


@dataclass
class Observation:
    result: Result = field(default_factory=lambda: Result("invalid"))
    generated: int = 0
    loaded: int = 0
    kept: int = 0
    active_objects: int = 0
    primary_failure: str = ""
    sliced: bool = False
    schemas_visited: int = 0
    dfs_checks: int = 0
    route: str = ""
    route_ms: float = 0.0
    omitted: int = 0
    cache_hit: str = ""
    transfer_map: tuple = ()
    match_ms: float = 0.0
    candidates: int = 0
    proposals: int = 0
    partial_checks: int = 0
    match_limit: str = ""
    proof_status: str = ""
    scope_objects: int = 0
    evidence_slot: int = -1
    proof_states: int = 0
    proof_rules: int = 0
    build_checks: int = 0
    proof_checks: int = 0
    build_ms: float = 0.0
    check_ms: float = 0.0
    fallback_ms: float = 0.0
    prepare_ms: float = 0.0
    select_ms: float = 0.0
    bfs_ms: float = 0.0
    verify_ms: float = 0.0
    recovery_ms: float = 0.0  # Subset of total time. Never add it a second time.
    join_probes: int = 0  # Rows tested for matches, excluding index construction.
    initial_facts: int = 0
    search_facts: int = 0
    forward_mode: str = ""
    forward_checks: int = 0
    forward_removed: int = 0
    forward_facts: int = 0
    source_forward_mode: str = ""
    source_forward_checks: int = 0  # Included in build_checks.
    source_forward_facts: int = 0
    probe_generated: int = 0  # Already included in generated.
    probe_checks: int = 0  # Already included in build_checks.
    # Optional initial-trigger maintenance. Timings already included in prepare_ms.
    trigger_ms: float = 0
    source_trigger_ms: float = 0
    trigger_reviewed: int = 0
    source_trigger_reviewed: int = 0
    trigger_rows: int = 0
    source_trigger_rows: int = 0
    trigger_overflow: int = 0
    source_trigger_overflow: int = 0
    starts: int = 0
    source_starts: int = 0
    terminal_rows: int = 0
    source_terminal_rows: int = 0
    terminal_skips: int = 0
    source_terminal_skips: int = 0
    group_reads: int = 0  # Single-successor membership lookups during preparation.
    source_group_reads: int = 0
    group_checks: int = 0  # Endpoint decisions charged against positive propagation.
    source_group_checks: int = 0
    group_hits: int = 0
    source_group_hits: int = 0
    resumed: int = 0  # Prefix already charged to generated / build_checks.
    source_resumed: int = 0


def _ms(start):
    return (perf_counter() - start) * 1000


class PlannerSession:
    """Reuse one parsed domain per immutable model version. No task or plan cache."""

    def __init__(self, source: SemanticSignature, arm: str):
        require(arm in ARMS, f"unknown planner arm {arm}")
        self.arm = arm
        self.artifact = None
        self._source = SemanticSignature.from_dict(json.loads(source.to_json()))
        self._model = self._source
        if arm in ("global", "full"):
            self.artifact = compile_verified(self._source, test_version="p1-contract")
            require(all(r["verified"] for r in self.artifact.log()[:2]),
                    "global rewrite rolled back")
            self._model = self.artifact.compiled()
        self._parsed = parse_domain(generate_domain(self._model))
        self._writes = {n for row in self._parsed[3].values()
                        for effects in row[-2:] for n, _ in effects}

    def _prepare(self, task):
        ref = Reference.capture(self._source, task)
        t = ref.task()
        pddl = generate_problem(self._model, t["name"], "lcos-r",
                                t["objects"], t["init"], t["goal"])
        return ref, parse_problem(pddl, *self._parsed[:3])

    def _choose(self, mode, objects, goal, forbidden, obs):
        _, types, _, all_actions = self._parsed
        choices = {t: [] for t in types}
        for name, typ in objects.items():
            for t in types[typ]:
                choices[t].append(name)
        obs.schemas_visited += len(all_actions)
        if mode == "mapping":
            return choices, all_actions
        return choices, relevance.demand_actions(all_actions, choices, goal, forbidden)

    def _use_slice(self, mode, moves, initial, goal, forbidden):
        return mode in ("slice", "full")

    def _verify(self, ref, problem, mode, result, limit, obs):
        return verify_result(ref, result, limit, observation=obs)

    def _select_moves(self, problem, mode, obs, deadline, instance_limit):
        """Return a reusable tuple or a budget result before search."""
        objects, initial, goal, forbidden = problem
        choices, actions = self._choose(mode, objects, goal, forbidden, obs)
        moves = []
        for move in ground_actions(actions, choices):
            if perf_counter() >= deadline:
                return Result("timeout")
            if obs.generated >= instance_limit:
                return Result("instance_limit")
            obs.generated += 1
            if mode != "mapping":
                # Only facts with no writer anywhere in the domain are static.
                if any(x[0] not in self._writes and x not in initial for x in move[2]):
                    continue
                if any(x[0] not in self._writes and x in initial for x in move[3]):
                    continue
            moves.append(move)
        moves = tuple(moves)
        obs.loaded += len(moves)
        if self._use_slice(mode, moves, initial, goal, forbidden):
            obs.sliced = True
            moves = relevance.ground_slice(moves, goal, forbidden)
        obs.kept += len(moves)
        obs.active_objects = len({x for move in moves for x in move[1]})
        return moves

    def _search_initial(self, problem, moves, mode):
        return problem[1]

    def _attempt(self, ref, problem, mode, obs, *, deadline, max_depth, nodes_limit,
                 instance_limit, verification_limit):
        _, initial, goal, forbidden = problem
        start = perf_counter()
        try:
            moves = self._select_moves(problem, mode, obs, deadline, instance_limit)
            if isinstance(moves, Result):
                return moves
            obs.initial_facts = len(initial)
            initial = self._search_initial(problem, moves, mode)
            obs.search_facts = len(initial)
        finally:
            obs.select_ms += _ms(start)
        start = perf_counter()
        result = search_grounded(initial, goal, forbidden, moves, start=start,
                                 deadline=deadline, max_depth=max_depth, nodes_limit=nodes_limit)
        obs.bfs_ms += _ms(start)
        start = perf_counter()
        checked = self._verify(ref, problem, mode, result, verification_limit, obs)
        obs.verify_ms += _ms(start)
        return checked

    def plan(self, task, *, max_depth=8, nodes_limit=50000, instance_limit=50000,
             verification_limit=200000, timeout_ms=30000):
        """On a rejected projection retry the unsliced view with remaining budgets.

        Limits remain unknown. A recovered answer still exposes the primary failure.
        """
        start = perf_counter()
        obs = Observation()
        try:
            require(min(max_depth, nodes_limit, instance_limit, verification_limit, timeout_ms)
                    >= 0, "negative budget")
            ref, problem = self._prepare(task)
            obs.prepare_ms = _ms(start)
            budget = dict(deadline=start + timeout_ms / 1000, max_depth=max_depth,
                          nodes_limit=nodes_limit, instance_limit=instance_limit,
                          verification_limit=verification_limit)
            try:
                r = self._attempt(ref, problem, self.arm, obs, **budget)
            except relevance.InvalidSlice as exc:
                r = Result("invalid_slice", reason=str(exc))
            if self.arm != "mapping" and r.status in ("invalid_slice", "rejected", "false_negative"):
                recovery = perf_counter()
                obs.primary_failure = r.status
                budget["nodes_limit"] -= r.bindings
                retried = self._attempt(ref, problem, "mapping", obs, **budget)
                r = replace(retried, bindings=r.bindings + retried.bindings,
                            expanded=r.expanded + retried.expanded)
                obs.recovery_ms = _ms(recovery)
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            r = Result("invalid", reason=str(exc))
        obs.result = replace(r, elapsed_ms=_ms(start))
        return obs
