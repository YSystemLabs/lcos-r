"""Opt-in forward upper bounds plus signed backward demand on authoritative streams."""
from time import perf_counter

from src.core.reachable_source import ReachableSource
from src.core.search import Result
from src.core.source_leaves import SourceLeaves
from src.core.source_triggers import SourceTriggers, source_pattern
from src.core.validation import require
from src.rewrite.forward import Forward
from src.rewrite.incremental import IncrementalSession, _Engine
from src.rewrite.leaf_groups import LeafGroups
from src.rewrite.trigger_index import PlannerTriggers, terminal_pattern


class _ReachEngine(_Engine):
    def __init__(self, model, strategy, limit, require_shortest):
        super().__init__(model, "both", require_shortest)
        incremental = strategy != "rebuild"
        self.grouped = strategy in ("group", "reuse", "combined")
        self.repair_projected = self.grouped
        self.remember = strategy in ("reuse", "combined")
        self.resume = strategy in ("resume", "combined")
        self.local = self.grouped or strategy in ("trigger", "rescan", "terminal", "resume")
        self.rescan = strategy == "rescan"
        bounded = self.local or strategy == "bounded"
        self.probe = bounded or strategy == "auto"
        if bounded:
            limit = min(limit, 64)
        self.forward = None
        if strategy != "source_only":
            self.forward = Forward(self._parsed[3], self._writes, limit, incremental)
            if bounded:
                self.seed_names = self.forward.growing
        if strategy != "plan_only":
            self._support = ReachableSource(self._source, limit, incremental, probe=self.probe,
                                            index_seeds=bounded)
        if self.local:
            self.planner_triggers = PlannerTriggers(self._parsed[3], self._writes, self.seed_names)
            self.source_triggers = SourceTriggers(self._support)
        if self.grouped or strategy in ("terminal", "resume"):
            self._support.resume = self.resume
            self.forward.pattern = terminal_pattern(self._parsed[3], self._writes)
            self._support.pattern = source_pattern(self._support)

    def reset(self):
        super().reset()
        self.change = None
        if getattr(self, "forward", None) is not None:
            self.forward.reset()
        if isinstance(self._support, ReachableSource):
            self._support.clear()

    def _prepare(self, store):
        result = super()._prepare(store)
        self.change = store.change
        if self.local:
            try:
                start = perf_counter()
                idx, world = self.planning, self.reference.world
                keys = self.planner_triggers.update(idx, self.route, self.change, self.rescan)
                if self.grouped and self.forward.pattern is not None and keys is not None:
                    if self.route != "delta":
                        idx.leaves = LeafGroups(self.forward.pattern, self.remember)
                    targets = {xs[0] for name, xs in result[1][2] | result[1][3]
                               if name in self.forward.growing}
                    idx.leaves.sync(idx, keys, self.change, targets)
                middle = perf_counter()
                touched = self.source_triggers.update(world, self.route, self.change, self.rescan)
                if self.grouped and self._support.pattern is not None and touched is not None:
                    if self.route != "delta":
                        world.leaves = SourceLeaves(self._support.pattern, self.remember)
                    world.leaves.sync(world, touched, self.change)
                self.index_ms = (middle - start) * 1000, (perf_counter() - middle) * 1000
            except Exception:
                self.reset()
                raise
        return result

    def _join(self, problem, mode, obs, deadline, instance_limit):
        if self.local:
            a, b = self.planner_triggers, self.source_triggers
            obs.trigger_ms, obs.source_trigger_ms = self.index_ms
            obs.trigger_reviewed, obs.source_trigger_reviewed = a.reviewed, b.reviewed
            obs.trigger_rows, obs.source_trigger_rows = a.probes, b.probes
            obs.trigger_overflow, obs.source_trigger_overflow = a.overflow, b.overflow
            obs.starts, obs.source_starts = len(self.planning.starts), len(self.reference.world.starts)
            if self.grouped and self.route != "repeat":
                if hasattr(self.planning, "leaves"):
                    obs.group_reads = self.planning.leaves.reads
                if hasattr(self.reference.world, "leaves"):
                    obs.source_group_reads = self.reference.world.leaves.reads
        if self.probe and self.resume:
            before = obs.generated
            join = super()._join
            attempted = False

            def pause():
                nonlocal attempted
                attempted = True
                predicate = self._possible(problem, obs, deadline)
                if predicate is None:
                    obs.resumed += obs.generated - before
                    return None
                # The unfiltered prefix could include impossible moves. Drop it.
                return join(problem, mode, obs, deadline, instance_limit, possible=predicate)

            try:
                moves = join(problem, mode, obs, deadline, instance_limit, pause=pause)
            finally:
                obs.probe_generated += min(16, obs.generated - before)
            if not attempted:
                obs.forward_mode = "backward"
                self.forward.reset()
            return moves
        if self.probe:
            before = obs.generated
            probe = super()._join(problem, mode, obs, deadline, min(instance_limit, before + 16))
            obs.probe_generated += obs.generated - before
            if (not isinstance(probe, Result) or probe.status != "instance_limit"
                    or obs.generated >= instance_limit):
                obs.forward_mode = "backward"
                self.forward.reset()
                return probe
        predicate = self._possible(problem, obs, deadline)
        return super()._join(problem, mode, obs, deadline, instance_limit, possible=predicate)

    def _possible(self, problem, obs, deadline):
        if self.forward is None:
            return None
        if self.forward.pattern is not None:
            self.forward.targets = problem[2] | problem[3]
        return self.forward.prepare(self.planning, self.revision, self.change, obs, deadline)

    def _attempt(self, ref, problem, mode, obs, **budgets):
        if self.repair_projected:
            self.repair_depth = budgets["max_depth"]
        try:
            return super()._attempt(ref, problem, mode, obs, **budgets)
        finally:
            self.repair_depth = None

    def _verify(self, ref, problem, mode, result, limit, obs):
        if not isinstance(self._support, ReachableSource):
            return super()._verify(ref, problem, mode, result, limit, obs)
        # Only pass the revision and the committed write, never candidate facts.
        self._support.context = self.revision, self.change, obs
        try:
            return super()._verify(ref, problem, mode, result, limit, obs)
        finally:
            self._support.context = None


class ReachabilitySession(IncrementalSession):
    """The existing load/apply/plan/invalidate contract, with independent reachability."""

    def __init__(self, model, strategy="delta", *, forward_limit=40000, require_shortest=True):
        require(strategy in ("delta", "rebuild", "auto", "bounded", "trigger", "rescan",
                             "terminal", "group", "reuse", "resume", "combined",
                             "source_only", "plan_only"),
                "unknown strategy")
        require(type(forward_limit) is int and forward_limit >= 0, "invalid forward budget")
        self._initialize(_ReachEngine(model, strategy, forward_limit, require_shortest))
