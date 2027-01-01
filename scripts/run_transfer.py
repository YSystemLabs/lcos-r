#!/usr/bin/env python3
"""Audit all inputs, then time the frozen P2 object-renaming experiment serially."""
import argparse
from collections import Counter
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
from src.experiment.transfer_audit import audit
from src.experiment.transfer_cases import ARMS, DEPTH, FAMILIES, MODES, SEEDS, renamed_prior, stream
from src.rewrite.transfer import TransferPlanner
from src.rewrite.versioned import VersionedPlanner


def measure(data, arm):
    totals = Counter()
    start = perf_counter_ns()
    planner = TransferPlanner() if arm == "transfer" else VersionedPlanner(arm)
    for _, model, tasks in data:
        planner.update(model)
        split = perf_counter_ns()
        observations = [planner.plan(t, max_depth=DEPTH) for t in tasks]
        end = perf_counter_ns()
        totals["setup"] += (split - start) / 1e6
        totals["query"] += (end - split) / 1e6
        _validate(tasks, observations)
        totals["max_cache"] = max(totals["max_cache"], len(planner._current._cache))
        for o in observations:
            totals["calls"] += 1
            totals["verified"] += int(o.result.status == "verified")
            totals["cross"] += int(o.cache_hit == "cross")
            totals["same"] += int(o.cache_hit == "same")
            totals["moved"] += int(bool(o.transfer_map))
            totals["fresh"] += int(o.proof_status == "certified")
            totals["caps"] += int(bool(o.match_limit))
            totals["fallback"] += int(bool(o.fallback_ms))
            totals["checks"] += o.dfs_checks + o.build_checks + o.proof_checks
            totals["candidates"] += o.candidates
            totals["proposals"] += o.proposals
            totals["match"] += o.match_ms
            totals["verify"] += o.verify_ms
            totals["bfs"] += o.bfs_ms
        start = perf_counter_ns()
    return dict(total=totals["setup"] + totals["query"], **totals)


def workloads(seed):
    for family, mode in product(FAMILIES, MODES):
        yield family, mode, list(stream(family, mode, seed))
    for width in (0, 5):
        yield "prior" + str(width), "prior", list(renamed_prior(width))


def timing(out):
    rows = []
    for block, (seed, order) in enumerate(zip(SEEDS, permutations(ARMS), strict=True)):
        for family, mode, inputs in workloads(seed):
            gc.collect()
            for slot, arm in enumerate(order):
                rows.append(dict(block=block, seed=seed, family=family, mode=mode, slot=slot,
                                 arm=arm, **measure(inputs, arm)))
        print("timed", seed, flush=True)
    _write(out / "times.csv", rows)
    _write(out / "peaks.csv", [
        dict(family=f, mode=m, arm=a, peak_bytes=_peak(measure, data, a))
        for f, m, data in workloads(SEEDS[0]) for a in ARMS])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, required=True)
    path = cli.parse_args().out
    path.mkdir(parents=True, exist_ok=True)
    env = dict(python=platform.python_version(), machine=platform.machine(), system=platform.system(),
               hash_seed=os.getenv("PYTHONHASHSEED", "random"))
    print(env, flush=True)
    _write(path / "environment.csv", [env])
    _write(path / "audit.csv", list(audit(path)))
    timing(path)
