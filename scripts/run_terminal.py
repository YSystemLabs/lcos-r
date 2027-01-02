#!/usr/bin/env python3
"""Run the separately registered terminal-successor experiment."""
import argparse
import gc
import os
from pathlib import Path
import platform
import sys
import tracemalloc

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.run_reach import run, validate
from scripts.run_trigger import record
from src.core.reference import Reference
from src.experiment.p1 import _write
from src.experiment.p2_audit import require
from src.experiment.terminal_cases import BLOCKS, DESIGNS, stream
from src.experiment.trigger_audit import graph


def trial(folder, memory=False):
    summaries, cases = [], []
    details = {f: [] for f, _ in DESIGNS}
    for seed, order in (BLOCKS[:1] if memory else BLOCKS):
        for f, n in DESIGNS:
            model, frames = stream(f, n, seed)
            key = dict(family=f, size=n, seed=seed)
            for slot, arm in enumerate(order):
                k = dict(**key, slot=slot, arm=arm)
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
                validate(frames, obs, allow_bypass=arm != "auto")
                for o in obs:
                    if arm != "auto":
                        require(max(o.forward_checks, o.source_forward_checks) <= 64, "work limit")
                    require(o.terminal_rows <= o.forward_checks and
                            o.source_terminal_rows <= o.source_forward_checks, "row accounting")
                if memory:
                    summaries.append(dict(**k, peak_bytes=peak))
                    continue
                summaries.append(record(k, ms, times, obs))
                if arm != "terminal":
                    continue
                for i, (row, o, elapsed) in enumerate(zip(frames, obs, times, strict=True)):
                    w = Reference.capture(model, row.task).interpreter()
                    length, _, _ = graph(w, f == "gated")
                    require(length == row.length, "oracle mismatch")
                    if length is not None:
                        w.replay(o.result.plan)
                    details[f].append(dict(**key, step=i, label=row.label, status=o.result.status,
                                           length=len(o.result.plan), proof_status=o.proof_status,
                                           total=elapsed, planner=o.forward_mode, source=o.source_forward_mode,
                                           forward=o.forward_checks, source_forward=o.source_forward_checks,
                                           rows=o.terminal_rows, source_rows=o.source_terminal_rows,
                                           skipped=o.terminal_skips, source_skipped=o.source_terminal_skips,
                                           kept=o.kept, rules=o.proof_rules))
                cases.append(dict(**key, cases=len(obs),
                                  positive=sum(r.length is not None for r in frames),
                                  negative=sum(r.length is None for r in frames)))
        print("peaks" if memory else "timed", seed, flush=True)
    _write(folder / ("peaks.csv" if memory else "times.csv"), summaries)
    if not memory:
        _write(folder / "trials.csv", cases)
        for f, items in details.items():
            _write(folder / f"steps_{f}.csv", items)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    out = parser.parse_args().out
    out.mkdir(parents=True, exist_ok=True)
    _write(out / "environment.csv", [dict(python=platform.python_version(), system=platform.system(),
                                           machine=platform.machine(), hash_seed=os.getenv("PYTHONHASHSEED"))])
    trial(out)
    trial(out, memory=True)
