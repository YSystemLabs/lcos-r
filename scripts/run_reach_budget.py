#!/usr/bin/env python3
"""Measure the price of bounding a propagation attempt, including the aborted work."""
import argparse
import gc
import os
from pathlib import Path
import platform
import sys
import tracemalloc

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.run_reach import run, summarize, validate
from scripts.run_reach_switch import audit
from src.core.reference import Reference
from src.experiment.early_audit import distance, packing_length
from src.experiment.p1 import _write
from src.experiment.p2_audit import require
from src.experiment.reach_budget_cases import BLOCKS, DESIGNS, PROPAGATION_CAP, inputs


def trial(out, memory=False):
    records = []
    details = {"pins": [], "other": []}
    for seed, order in (BLOCKS[:1] if memory else BLOCKS):
        for family, n in DESIGNS:
            model, frames = inputs(family, n, seed)
            oracle = packing_length if family == "packing" else distance
            if not memory:
                for frame in frames:
                    w = Reference.capture(model, frame.task).interpreter()
                    require(oracle(w) == frame.length, "independent reference")
            for slot, arm in enumerate(order):
                key = dict(family=family, size=n, seed=seed, slot=slot, arm=arm)
                gc.collect()
                if memory:
                    tracemalloc.start()
                try:
                    ms, times, obs = run(model, frames, arm)
                    if memory:
                        peak = tracemalloc.get_traced_memory()[1]
                finally:
                    if memory:
                        tracemalloc.stop()
                validate(frames, obs, allow_bypass=arm == "bounded")
                if arm == "bounded":
                    require(all(max(o.forward_checks, o.source_forward_checks) <= PROPAGATION_CAP
                                for o in obs), "unbounded")
                    if family == "dormant":
                        require(obs[1].kept == obs[1].proof_rules == 7, "dormant boundary")
                if memory:
                    records.append(dict(**key, peak_bytes=peak))
                    continue
                records.append(dict(**summarize(key, ms, times, obs),
                                    planner_abort=sum(o.forward_mode == "bypass" for o in obs),
                                    source_abort=sum(o.source_forward_mode == "bypass" for o in obs),
                                    peak_planner=max(o.forward_checks for o in obs),
                                    peak_source=max(o.source_forward_checks for o in obs),
                                    edit_kept=obs[1].kept, edit_rules=obs[1].proof_rules))
                if arm == "bounded":
                    target = details["pins" if family.startswith("pins") else "other"]
                    for i, (row, elapsed, o) in enumerate(zip(frames, times, obs, strict=True)):
                        target.append(dict(family=family, size=n, seed=seed, step=i, label=row.label,
                                           status=o.result.status, length=len(o.result.plan), total=elapsed,
                                           planner=o.forward_mode, source=o.source_forward_mode,
                                           forward=o.forward_checks, source_forward=o.source_forward_checks,
                                           kept=o.kept, source_rules=o.proof_rules))
        print("peaks" if memory else "timed", seed, flush=True)
    if not memory:
        for name, data in details.items():
            _write(out / f"{name}.csv", data)
    _write(out / ("peaks.csv" if memory else "times.csv"), records)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    folder = parser.parse_args().out
    folder.mkdir(parents=True, exist_ok=True)
    _write(folder / "environment.csv", [dict(python=platform.python_version(), system=platform.system(),
                                             machine=platform.machine(), hash_seed=os.getenv("PYTHONHASHSEED"))])
    _write(folder / "prior.csv", list(audit("bounded", cap=PROPAGATION_CAP)))
    trial(folder)
    trial(folder, memory=True)
