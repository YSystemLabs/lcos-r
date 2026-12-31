#!/usr/bin/env python3
"""Post-hoc check: change object tie-breaking without changing the world."""
from copy import deepcopy
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.experiment.p1 import DEFAULT, _write, check, inputs
from src.experiment.p1_cases import stress
from src.rewrite.planner import ARMS, PlannerSession


def targets_first(task):
    t = deepcopy(task)
    rename = {f"d{i:02}": f"zz{i:02}" for i in range(t["n"])}
    t["objects"] = {rename.get(k, k): v for k, v in t["objects"].items()}
    for atom in t["init"] + t["goal"]:
        atom.args = [rename.get(v, v) for v in atom.args]
    return t


def compare(out):
    source, deltas, _ = inputs()
    for delta in deltas.values():
        source = source.merge(delta)
    rows, raised = [], []
    for arm in ARMS:
        session = PlannerSession(source, arm)
        for task in stress():
            for order, t in (("target_last", task), ("target_first", targets_first(task))):
                obs = session.plan(t)
                check(t, obs, allow_limits=True)
                rows.append(dict(arm=arm, family=t["family"], n=t["n"], order=order,
                                 status=obs.result.status, bindings=obs.result.bindings,
                                 expanded=obs.result.expanded, kept=obs.kept))
                if obs.result.status == "binding_limit":
                    retry = session.plan(t, nodes_limit=1000000)
                    check(t, retry, allow_limits=True)
                    raised.append(dict(arm=arm, family=t["family"], n=t["n"], order=order,
                                       nodes_limit=1000000, status=retry.result.status,
                                       bindings=retry.result.bindings, steps=len(retry.result.plan)))
    out.mkdir(exist_ok=True, parents=True)
    if raised:
        _write(out / "raised_budget.csv", raised)
    _write(out / "sensitivity.csv", rows)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT)
    compare(parser.parse_args().out)
