#!/usr/bin/env python3
"""Measure maintenance and end-to-end costs on identical streams. Never time the oracle."""
import argparse
import gc
import os
from pathlib import Path
import platform
import sys
import tracemalloc

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.run_reach import run, summarize, validate
from src.experiment.p1 import _write
from src.experiment.p2_audit import require
from src.experiment.trigger_cases import DESIGNS, SEEDS, blocks, workload

FIELDS = ("trigger_reviewed", "source_trigger_reviewed", "trigger_rows", "source_trigger_rows",
          "trigger_overflow", "source_trigger_overflow", "trigger_ms", "source_trigger_ms")


def record(key, ms, times, obs):
    row = summarize(key, ms, times, obs)
    for field in FIELDS:
        values = [getattr(o, field) for o in obs]
        row[field] = sum(values)
        if field.endswith("reviewed"):
            row["cold_" + field] = values[0]
            row["max_warm_" + field] = max(values[1:])
    row.update(positive=sum(o.result.status == "verified" for o in obs),
               stops=sum(o.forward_mode == "bypass" for o in obs),
               source_stops=sum(o.source_forward_mode == "bypass" for o in obs),
               edit_kept=obs[1].kept, edit_rules=obs[1].proof_rules,
               max_forward=max(o.forward_checks for o in obs),
               max_source=max(o.source_forward_checks for o in obs))
    return row


def details(key, frames, times, obs):
    for i, (frame, elapsed, o) in enumerate(zip(frames, times, obs, strict=True)):
        yield dict(**key, step=i, label=frame.label, total=elapsed,
                   status=o.result.status, length=len(o.result.plan), proof_status=o.proof_status,
                   planner=o.forward_mode, source=o.source_forward_mode, starts=o.starts,
                   source_starts=o.source_starts, forward=o.forward_checks,
                   source_forward=o.source_forward_checks, kept=o.kept, rules=o.proof_rules,
                   **{f: getattr(o, f) for f in FIELDS})


def trial(out, memory=False):
    peaks = []
    timesheets = {f: [] for f, _ in DESIGNS}
    steps = {f: [] for f, _ in DESIGNS}
    for seed, order in blocks():
        if memory and seed != SEEDS[0]:
            break
        for f, size in DESIGNS:
            model, frames = workload(f, size, seed)
            comparisons = []
            for slot, arm in enumerate(order):
                key = dict(family=f, size=size, seed=seed, slot=slot, arm=arm)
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
                validate(frames, obs, allow_bypass=arm in ("bounded", "trigger", "rescan"))
                if arm in ("bounded", "trigger", "rescan"):
                    require(all(max(o.forward_checks, o.source_forward_checks) <= 64 for o in obs),
                            "propagation exceeded 64")
                if arm in ("trigger", "rescan"):
                    comparisons.append([(o.starts, o.source_starts, o.forward_mode, o.source_forward_mode,
                                         o.kept, o.proof_rules, o.result.status, len(o.result.plan))
                                        for o in obs])
                if memory:
                    peaks.append(dict(**key, peak_bytes=peak))
                    continue
                timesheets[f].append(record(key, ms, times, obs))
                if arm == "trigger":
                    steps[f].extend(details(key, frames, times, obs))
            require(len(comparisons) == 2 and comparisons[0] == comparisons[1],
                    ("trigger/rescan disagreement", f, size, seed))
        print("peaks" if memory else "timed", seed, flush=True)
    if memory:
        _write(out / "peaks.csv", peaks)
    else:
        for family in timesheets:
            _write(out / f"times_{family}.csv", timesheets[family])
            _write(out / f"steps_{family}.csv", steps[family])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    folder = parser.parse_args().out
    folder.mkdir(parents=True, exist_ok=True)
    _write(folder / "environment.csv", [dict(python=platform.python_version(), system=platform.system(),
                                             machine=platform.machine(), hash_seed=os.getenv("PYTHONHASHSEED"))])
    trial(folder)
    trial(folder, memory=True)
