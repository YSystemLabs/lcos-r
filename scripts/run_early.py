#!/usr/bin/env python3
"""Reproduce both the correctness and cost comparisons, without timing the oracles."""
import argparse
import gc
import os
from pathlib import Path
import platform
import sys
from time import perf_counter_ns
import tracemalloc

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.experiment.early_audit import audit
from src.experiment.early_cases import ARMS, BLOCKS, JOBS, LIMITS, SIZES, workload
from src.experiment.p1 import _write, check
from src.experiment.p2_audit import require
from src.rewrite.early import EarlySession
from src.rewrite.partial_transfer import PartialTransferPlanner


def run(model, tasks, arm):
    start = perf_counter_ns()
    if arm == "legacy":
        session = PartialTransferPlanner(reuse=False)
        session.update(model)
    else:
        session = EarlySession(model, arm)
    ready = perf_counter_ns()
    observations = [session.plan(t, **LIMITS) for t in tasks]
    return (perf_counter_ns() - start) / 1e6, (ready - start) / 1e6, observations


def validate(tasks, observations, arm):
    for task, obs in zip(tasks, observations, strict=True):
        check(task, obs, allow_limits=arm in ("product", "legacy"))
        require(not obs.cache_hit and not obs.primary_failure, "unexpected reuse or recovery")
        require(obs.dfs_checks + obs.build_checks + obs.proof_checks <= LIMITS["verification_limit"],
                "verification budget exceeded")
        if obs.result.status == "verified":
            require(not obs.proof_status, "positive used negative proof")


def order_for(size, block, order):
    if size == 1000:
        return order
    # Keep the order of the three primary arms. Alternate legacy before and after.
    return order + ("legacy",) if block % 2 else ("legacy",) + order


def measure(out):
    times, details = [], {f: [] for f in JOBS}
    for block, (seed, order) in enumerate(BLOCKS):
        for family, jobs in JOBS.items():
            for size in SIZES:
                m, tasks = workload(family, size, seed)
                for slot, arm in enumerate(order_for(size, block, order)):
                    gc.collect()
                    ms, setup, obs = run(m, tasks, arm)
                    validate(tasks, obs, arm)
                    key = dict(family=family, size=size, seed=seed, slot=slot, arm=arm)
                    known = sum(o.result.status in ("unsolvable", "verified") for o in obs)
                    times.append(dict(**key, known=known, jobs=len(tasks), total=ms, setup=setup,
                                      prepare=sum(o.prepare_ms for o in obs),
                                      select=sum(o.select_ms for o in obs),
                                      bfs=sum(o.bfs_ms for o in obs),
                                      verify=sum(o.verify_ms for o in obs),
                                      recovery=sum(o.recovery_ms for o in obs)))
                    for job, o in zip(jobs, obs, strict=True):
                        details[family].append(dict(
                            **key, job=job, status=o.result.status, steps=len(o.result.plan),
                            generated=o.generated, probes=o.join_probes, kept=o.kept,
                            objects=o.active_objects, bindings=o.result.bindings,
                            expanded=o.result.expanded, build=o.build_checks, proof=o.proof_checks,
                            dfs=o.dfs_checks, gate=o.proof_status, elapsed=o.result.elapsed_ms,
                            prepare=o.prepare_ms, select=o.select_ms, bfs=o.bfs_ms, verify=o.verify_ms))
        print("timed", seed, flush=True)
    _write(out / "times.csv", times)
    for family, rows in details.items():
        _write(out / f"{family}.csv", rows)


def peaks(out):
    seed, _ = BLOCKS[0]
    rows = []
    for family in JOBS:
        for size in SIZES:
            m, tasks = workload(family, size, seed)
            for arm in order_for(size, 0, ARMS):
                gc.collect()
                tracemalloc.start()
                try:
                    _, _, obs = run(m, tasks, arm)
                    peak = tracemalloc.get_traced_memory()[1]
                finally:
                    tracemalloc.stop()
                validate(tasks, obs, arm)
                known = sum(o.result.status in ("unsolvable", "verified") for o in obs)
                rows.append(dict(family=family, size=size, seed=seed, arm=arm,
                                 known=known, jobs=len(obs), peak_bytes=peak))
    _write(out / "peaks.csv", rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    env = dict(python=platform.python_version(), implementation=platform.python_implementation(),
               machine=platform.machine(), system=platform.system(),
               hash_seed=os.getenv("PYTHONHASHSEED", "random"))
    print(env, flush=True)
    _write(args.out / "environment.csv", [env])
    audit(args.out)
    measure(args.out)
    peaks(args.out)
