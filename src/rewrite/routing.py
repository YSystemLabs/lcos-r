"""Opt-in P2 comparison of the two negative verifiers and a frozen selector."""
from collections import Counter
from math import prod
from time import perf_counter

from src.core.prebound import verify_bound
from src.core.validation import require
from src.rewrite.proof import ProofSession


class RoutingSession(ProofSession):
    def __init__(self, source, policy="auto"):
        require(policy in ("bound", "local", "auto"), "unknown route")
        super().__init__(source)
        self._policy = policy

    def _verify(self, ref, problem, mode, result, limit, obs):
        if result.status == "exhausted" and mode != "mapping":
            obs.route = self._policy
            if obs.route == "auto":
                start = perf_counter()
                _, parents, _, actions = self._parsed
                sizes = Counter(t for typ in problem[0].values() for t in parents[typ])
                total = sum(prod(sizes[t] for t in row[0].values()) for row in actions.values())
                obs.omitted = total - obs.generated
                obs.route = "local" if obs.omitted >= 5 else "bound"
                obs.route_ms = (perf_counter() - start) * 1000
            if obs.route == "bound":
                return verify_bound(ref, result, limit, obs)
        return super()._verify(ref, problem, mode, result, limit, obs)
