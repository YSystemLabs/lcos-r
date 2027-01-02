"""Opt-in forward upper bounds plus signed backward demand on authoritative streams."""
from time import perf_counter

from src.core.reachable_source import ReachableSource
from src.core.search import Result
from src.core.source_triggers import SourceTriggers, source_pattern
from src.core.validation import require
from src.rewrite.forward import Forward
from src.rewrite.incremental import IncrementalSession, _Engine
from src.rewrite.trigger_index import PlannerTriggers, terminal_pattern


class _ReachEngine(_Engine):
    def __init__(self, model, strategy, limit, require_shortest):
        super().__init__(model, "both", require_shortest)
        incremental = strategy != "rebuild"
        self.local = strategy in ("trigger", "rescan", "terminal")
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
        if strategy == "terminal":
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
                self.planner_triggers.update(self.planning, self.route, self.change, self.rescan)
                middle = perf_counter()
                self.source_triggers.update(self.reference.world, self.route, self.change, self.rescan)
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
        if self.probe:
            before = obs.generated
            probe = super()._join(problem, mode, obs, deadline, min(instance_limit, before + 16))
            obs.probe_generated += obs.generated - before
            if (not isinstance(probe, Result) or probe.status != "instance_limit"
                    or obs.generated >= instance_limit):
                obs.forward_mode = "backward"
                self.forward.reset()
                return probe
        predicate = None
        if self.forward is not None:
            if self.forward.pattern is not None:
                self.forward.targets = problem[2] | problem[3]
            predicate = self.forward.prepare(self.planning, self.revision, self.change, obs, deadline)
        return super()._join(problem, mode, obs, deadline, instance_limit, possible=predicate)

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
                             "terminal", "source_only", "plan_only"),
                "unknown strategy")
        require(type(forward_limit) is int and forward_limit >= 0, "invalid forward budget")
        self._initialize(_ReachEngine(model, strategy, forward_limit, require_shortest))
