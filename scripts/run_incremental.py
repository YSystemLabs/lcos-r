#!/usr/bin/env python3
"""Run the predeclared 5-arm experiment sequentially. Exclude input authorship and audits."""
import argparse
import gc
import os
from pathlib import Path
import platform
import sys
from time import perf_counter_ns
import tracemalloc

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.experiment.incremental_audit import audit, designs, equivalent, recovery
from src.experiment.incremental_cases import FAMILIES, LIMITS, SEEDS, blocks, stream
from src.experiment.p1 import _write
from src.experiment.p2_audit import require
from src.rewrite.early import CompactSession
from src.rewrite.incremental import IncrementalSession


def measure(model, frames, arm):
    start = perf_counter_ns()
    if arm == "full":
        solver = CompactSession(model)
    else:
        solver = IncrementalSession(model, "both" if arm == "fresh" else arm)
    initialized = perf_counter_ns()
    times, observations = [], []
    for i, row in enumerate(frames):
        before = perf_counter_ns()
        if arm == "full":
            request = row.task
        elif i == 0 or arm == "fresh":
            request = solver.load(row.task)
        else:
            request = solver.apply(request, **row.update)
        ready = perf_counter_ns()
        o = solver.plan(request, **LIMITS)
        end = perf_counter_ns()
        times.append(((end - start) / 1e6, (ready - before) / 1e6))
        observations.append(o)
    return (initialized - start) / 1e6, times, observations


def validate(frames, runs):
    for arm, (_, _, observations) in runs.items():
        for i, (row, full, o) in enumerate(zip(frames, runs["full"][2], observations, strict=True)):
            equivalent(row.expected(), full, o)
            if arm != "full":
                expected = "snapshot" if arm == "fresh" or not i else "delta"
                require(o.route == expected, (arm, i, o.route))


def summary(key, setup, times, observations):
    return dict(**key, total=times[-1][0], cold=times[0][0], setup=setup,
                writes=sum(t[1] for t in times), prepare=sum(o.prepare_ms for o in observations),
                select=sum(o.select_ms for o in observations), bfs=sum(o.bfs_ms for o in observations),
                verify=sum(o.verify_ms for o in observations), hot=(times[-1][0] - times[0][0]) / 12,
                known=len(observations), rebuilds=sum(o.route != "delta" for o in observations),
                bindings=sum(o.result.bindings for o in observations),
                build=sum(o.build_checks for o in observations), proof=sum(o.proof_checks for o in observations),
                dfs=sum(o.dfs_checks for o in observations))


def measure_all(out, memory=False):
    batches, prefixes, details = [], [], []
    for seed, order in list(blocks())[:1 if memory else None]:
        for family, size, background in designs():
            model, frames = stream(family, size, seed, background=background)
            runs = {}
            for slot, arm in enumerate(order):
                key = dict(family=family, size=size, background=int(background), seed=seed,
                           slot=slot, arm=arm)
                gc.collect()
                if memory:
                    tracemalloc.start()
                try:
                    setup, times, obs = measure(model, frames, arm)
                    if memory:
                        peak = tracemalloc.get_traced_memory()[1]
                finally:
                    if memory:
                        tracemalloc.stop()
                runs[arm] = (setup, times, obs)
                if memory:
                    batches.append(dict(**key, peak_bytes=peak))
                    continue
                batches.append(summary(key, setup, times, obs))
                prefixes.append(dict(**key, **{f"t{i}": pair[0] for i, pair in enumerate(times)}))
                if seed == SEEDS[0] and size == 1000 and background:
                    for i, (frame, o) in enumerate(zip(frames, obs, strict=True)):
                        details.append(dict(**key, step=i, job=frame.label, route=o.route or "full",
                                            status=o.result.status, steps=len(o.result.plan),
                                            generated=o.generated, bindings=o.result.bindings,
                                            build=o.build_checks, proof=o.proof_checks, dfs=o.dfs_checks,
                                            write=times[i][1], plan=o.result.elapsed_ms,
                                            verify=o.verify_ms))
            validate(frames, runs)
        print("peak" if memory else "timed", seed, flush=True)
    if memory:
        _write(out / "peaks.csv", batches)
    else:
        _write(out / "times.csv", batches)
        for f in FAMILIES:
            _write(out / f"prefix_{f}.csv", [r for r in prefixes if r["family"] == f])
        _write(out / "details.csv", details)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--part", choices=("all", "audit", "timing", "memory"), default="all")
    args = cli.parse_args()
    folder = args.out
    folder.mkdir(parents=True, exist_ok=True)
    env = dict(python=platform.python_version(), machine=platform.machine(), system=platform.system(),
               hash_seed=os.getenv("PYTHONHASHSEED", "random"))
    print(env, flush=True)
    _write(folder / "environment.csv", [env])
    if args.part in ("all", "audit"):
        audit(folder)
    if args.part in ("all", "timing"):
        measure_all(folder)
        _write(folder / "recovery.csv", [recovery(f, s) for f in FAMILIES for s in SEEDS])
    if args.part in ("all", "memory"):
        measure_all(folder, memory=True)
