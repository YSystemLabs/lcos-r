#!/usr/bin/env python3
"""Audit and time the predeclared P2 local proof experiments."""
import argparse
import gc
from itertools import permutations, product
import os
from pathlib import Path
import platform
import sys
from time import perf_counter_ns

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.experiment.p1 import _write
from src.experiment.p2x import _peak, _validate
from src.experiment.partial_audit import audit
from src.experiment.partial_cases import ARMS, DEPTH, FAMILIES, JOBS, SEEDS, SIZES, workload
from src.rewrite.partial_transfer import PartialTransferPlanner
from src.rewrite.routing import RoutingSession


def measure(model, tasks, arm):
    start = perf_counter_ns()
    if arm == "bound":
        solver = RoutingSession(model, "bound")
    else:
        solver = PartialTransferPlanner(reuse=arm == "reuse")
        solver.update(model)
    setup = (perf_counter_ns() - start) / 1e6
    obs = [solver.plan(t, max_depth=DEPTH) for t in tasks]
    total = (perf_counter_ns() - start) / 1e6
    _validate(tasks, obs)
    return dict(total=total, setup=setup, **{"job_" + job: o.result.elapsed_ms for job, o in zip(JOBS, obs)},
                select=sum(o.select_ms for o in obs), verify=sum(o.verify_ms for o in obs),
                support_ms=sum(o.build_ms for o in obs), match=sum(o.match_ms for o in obs),
                closure=sum(o.check_ms for o in obs), full=sum(o.dfs_checks for o in obs),
                support=sum(o.build_checks for o in obs), steps=sum(o.proof_checks for o in obs),
                hits=sum(bool(o.cache_hit) for o in obs), fallback=sum(bool(o.fallback_ms) for o in obs),
                limits=sum(bool(o.match_limit) for o in obs))


def timing(out):
    rows = []
    for block, (seed, order) in enumerate(zip(SEEDS, permutations(ARMS), strict=True)):
        for family, size in product(FAMILIES, SIZES):
            model, tasks = workload(family, size, seed)
            gc.collect()
            for slot, arm in enumerate(order):
                row = measure(model, tasks, arm)
                rows.append(dict(block=block, seed=seed, family=family, size=size, slot=slot,
                                 arm=arm, **row))
        print("timed", seed, flush=True)
    _write(out / "times.csv", rows)
    _write(out / "peaks.csv", [dict(family=f, size=n, arm=arm,
                                     peak_bytes=_peak(measure, *workload(f, n, SEEDS[0]), arm))
                               for f, n, arm in product(FAMILIES, SIZES, ARMS)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--part", choices=("all", "audit", "timing"), default="all")
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    env = dict(python=platform.python_version(), machine=platform.machine(), system=platform.system(),
               hash_seed=os.getenv("PYTHONHASHSEED", "random"))
    print(env, flush=True)
    _write(args.out / "environment.csv", [env])
    if args.part != "timing":
        audit(args.out)
    if args.part != "audit":
        timing(args.out)
