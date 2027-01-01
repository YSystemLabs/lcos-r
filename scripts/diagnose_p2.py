#!/usr/bin/env python3
"""Recheck capped P2 negatives with the unprojected source only. No speed comparisons."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.core.reference import Reference
from src.experiment.p1 import _write
from src.experiment.p1_cases import case
from src.experiment.p15 import source_model
from src.experiment.p15_cases import grow
from src.experiment.p2 import OUT
from src.experiment.p2_cases import FAMILIES, workload


def diagnose(out):
    records = []
    budget = 2000000

    def confirm(model, task, n):
        # Bypass both search and the per-version guard cache.
        world = Reference.capture(model, task).interpreter()
        status = world.reachability(budget)
        checks = world.reachability_checks
        if status != "unreachable" or not 200000 < checks <= budget:
            raise ValueError((task["name"], status, checks))
        records.append(dict(task=task["name"], n=n, budget=budget,
                            status=status, full_checks=checks))
        print(records[-1], flush=True)

    for family in FAMILIES:
        model, tasks = workload(family, 14)
        for t in tasks[:2]:
            confirm(model, t, 14)
    source, _ = source_model()
    t = case("side_device", "", "r:agent target:oven side:kettle",
             "reachable r side", "powered_on target", None)
    confirm(grow(source, 12, False), t, 12)
    out.mkdir(parents=True, exist_ok=True)
    _write(out / "full_recheck.csv", records)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    diagnose(parser.parse_args().out)
