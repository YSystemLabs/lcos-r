#!/usr/bin/env python3
"""End-to-end paired measurements. Validate all arms outside the batch clocks."""
import argparse
import gc
import os
from pathlib import Path
import platform
import sys
import tracemalloc

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.run_reach import run, validate
from src.core.reference import Reference
from src.experiment.early_audit import packing_length
from src.experiment.p1 import _write
from src.experiment.p2_audit import require
from src.experiment.reuse_cases import DESIGNS, blocks, workload
from src.experiment.trigger_audit import graph

COUNTERS = ("forward_checks", "source_forward_checks", "group_reads", "source_group_reads",
            "group_checks", "source_group_checks", "group_hits", "source_group_hits",
            "resumed", "source_resumed", "kept", "proof_rules", "generated", "build_checks")


def observe(key, elapsed, times, results):
    r = dict(**key, total=elapsed, cold=times[0], warm=sum(times[1:]) / (len(times) - 1),
             known=len(times), positive=sum(o.result.status == "verified" for o in results),
             stops=sum(o.forward_mode == "bypass" for o in results),
             source_stops=sum(o.source_forward_mode == "bypass" for o in results),
             max_forward=max(o.forward_checks for o in results),
             max_source=max(o.source_forward_checks for o in results),
             first_kept=results[0].kept, first_rules=results[0].proof_rules,
             prepare=sum(o.prepare_ms for o in results), verify=sum(o.verify_ms for o in results))
    r.update({k: sum(getattr(o, k) for o in results) for k in COUNTERS})
    return r


def check_batch(model, family, frames, runs):
    for i, frame in enumerate(frames):
        w = Reference.capture(model, frame.task).interpreter()
        length = packing_length(w) if family == "packing" else graph(w, family == "gated")[0]
        require(length == frame.length, ("oracle", family, frame.label))
        for arm, batch in runs.items():
            o = batch[i]
            if length is not None:
                w.replay(o.result.plan)
            if arm != "auto":
                require(max(o.forward_checks, o.source_forward_checks) <= 64, "forward budget")
            require(o.group_checks + o.terminal_rows <= o.forward_checks and
                    o.source_group_checks + o.source_terminal_rows <= o.source_forward_checks, "charges")
            if arm in ("resume", "combined"):
                require(o.resumed == (16 if o.forward_mode == "bypass" else 0)
                        and o.source_resumed == (32 if o.source_forward_mode == "bypass" else 0),
                        "resumption")
        if family == "pins17":
            a, b = runs["terminal"][i], runs["resume"][i]
            require(a.generated - b.generated == 16 and a.build_checks - b.build_checks == 32
                    and a.kept == b.kept and a.proof_rules == b.proof_rules, "prefix accounting")


def trial(folder, memory=False):
    summaries = {f: [] for f, _ in DESIGNS}
    details = {f: [] for f, _ in DESIGNS}
    peaks = []
    for seed, order in blocks():
        for f, n in DESIGNS:
            model, frames = workload(f, n, seed)
            batches = {}
            for slot, arm in enumerate(order):
                key = dict(family=f, size=n, seed=seed, slot=slot, arm=arm)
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
                batches[arm] = obs
                if memory:
                    peaks.append(dict(**key, peak_bytes=peak))
                    continue
                summaries[f].append(observe(key, ms, times, obs))
                if arm != "combined":
                    continue
                for i, (frame, t, o) in enumerate(zip(frames, times, obs, strict=True)):
                    details[f].append(dict(seed=seed, step=i, label=frame.label, total=t,
                                           status=o.result.status, length=len(o.result.plan),
                                           proof=o.proof_status, planner=o.forward_mode,
                                           source=o.source_forward_mode,
                                           **{k: getattr(o, k) for k in COUNTERS}))
            check_batch(model, f, frames, batches)
        print("peaks" if memory else "timed", seed, flush=True)
        if memory:
            _write(folder / "peaks.csv", peaks)
            break
        for f, _ in DESIGNS:
            _write(folder / ("times_" + f + ".csv"), summaries[f])
            _write(folder / ("steps_" + f + ".csv"), details[f])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    out = parser.parse_args().out
    out.mkdir(parents=True, exist_ok=True)
    _write(out / "environment.csv", [dict(python=platform.python_version(), system=platform.system(),
                                           machine=platform.machine(), hash_seed=os.getenv("PYTHONHASHSEED"))])
    trial(out)
    trial(out, memory=True)
