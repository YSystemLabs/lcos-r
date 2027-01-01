#!/usr/bin/env python3
"""Post-hoc negative control: a reachable side device, an unreachable target."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.core.reference import Interpreter
from src.experiment.p1 import _write
from src.experiment.p1_cases import case
from src.experiment.p15 import OUT, source_model
from src.experiment.p15_cases import grow
from src.rewrite.locality import LocalSession


class CountSourceChecks(Interpreter):
    checks = 0

    def _advance(self, state, action, assignment):
        self.checks += 1
        return super()._advance(state, action, assignment)


def diagnose(out):
    t = case("side_device", "", "r:agent target:oven side:kettle",
             "reachable r side", "powered_on target", None)
    base, _ = source_model()
    rows = []
    for n in (0, 4, 8, 10, 12):
        model = grow(base, n, False)
        session = LocalSession(model, "indexed")
        obs = session.plan(t)
        # With no item, the only bindings are two press actions and two
        # per inspection. Only the side device can change. Its power bit
        # and each pair of log bits can switch independently from 0 to 1.
        states = 2 ** (n + 1)
        expected = 2 * (n + 1) * states
        status = "verification_limit" if expected > 200000 else "unsolvable"
        if obs.primary_failure or obs.result.status != status:
            raise AssertionError(obs)
        full = CountSourceChecks(model, t)
        answer = full.reachability(1000000)
        if answer != "unreachable" or full.checks != expected:
            raise AssertionError((n, answer, full.checks))
        raised = session.plan(t, verification_limit=1000000)
        if raised.primary_failure or raised.result.status != "unsolvable":
            raise AssertionError(raised)
        rows.append(dict(modules=n, possible_states=states, bfs_bindings=obs.result.bindings,
                         verification_ms=obs.verify_ms, status=obs.result.status,
                         full_dfs_checks=full.checks, raised_status=raised.result.status))
    out.mkdir(exist_ok=True, parents=True)
    _write(out / "negative_control.csv", rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    diagnose(parser.parse_args().out)
