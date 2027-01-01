"""Opt-in forward upper bounds plus signed backward demand on authoritative streams."""
from src.core.reachable_source import ReachableSource
from src.core.validation import require
from src.rewrite.forward import Forward
from src.rewrite.incremental import IncrementalSession, _Engine


class _ReachEngine(_Engine):
    def __init__(self, model, strategy, limit, require_shortest):
        super().__init__(model, "both", require_shortest)
        incremental = strategy != "rebuild"
        self.forward = None
        if strategy != "source_only":
            self.forward = Forward(self._parsed[3], self._writes, limit, incremental)
        if strategy != "plan_only":
            self._support = ReachableSource(self._source, limit, incremental)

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
        return result

    def _join(self, problem, mode, obs, deadline, instance_limit):
        predicate = None
        if self.forward is not None:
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
        require(strategy in ("delta", "rebuild", "source_only", "plan_only"), "unknown strategy")
        require(type(forward_limit) is int and forward_limit >= 0, "invalid forward budget")
        self._initialize(_ReachEngine(model, strategy, forward_limit, require_shortest))
