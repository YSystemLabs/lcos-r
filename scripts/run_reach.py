#!/usr/bin/env python3
"""Paired costs for forward feasibility and backward demand. Run one interpreter at a time."""
import argparse
import gc
import os
from pathlib import Path
import platform
import sys
from time import perf_counter_ns
import tracemalloc

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.experiment.p1 import _write, check
from src.experiment.p2_audit import require
from src.experiment.reach_audit import audit, recovery
from src.experiment.reach_cases import BLOCKS, BUDGETS, FAMILIES, FORWARD_LIMIT, SIZES, guarded, sequence
from src.rewrite.incremental import IncrementalSession
from src.rewrite.reachability import ReachabilitySession


def run(model, frames, arm):
    start = perf_counter_ns()
    if arm == "backward":
        solver = IncrementalSession(model, require_shortest=True)
    else:
        solver = ReachabilitySession(model, arm, forward_limit=FORWARD_LIMIT, require_shortest=True)
    observations, times = [], []
    for i, row in enumerate(frames):
        before = perf_counter_ns() if i else start
        revision = solver.apply(revision, **row.update) if i else solver.load(row.task)
        o = solver.plan(revision, **BUDGETS)
        end = perf_counter_ns()
        times.append((end - before) / 1e6)
        observations.append(o)
    return (end - start) / 1e6, times, observations


def validate(frames, obs, *, allow_bypass=False):
    for row, o in zip(frames, obs, strict=True):
        check(row.expected(), o)
        require(o.build_checks + o.proof_checks + o.dfs_checks <= BUDGETS["verification_limit"],
                "source budget")
        require(not o.cache_hit and (allow_bypass or "bypass" not in (o.forward_mode, o.source_forward_mode)),
                "unexpected proof reuse or forward bypass")
        if row.length is not None:
            require(o.proof_status == "minimum_proved", "missing shortest proof")
        else:
            require(o.proof_status == "support_proved", "unexpected fallback")


def summarize(key, ms, times, obs):
    def total(field):
        return sum(getattr(o, field) for o in obs)
    return dict(**key, total=ms, cold=times[0], warm=sum(times[1:]) / (len(times) - 1),
                attach=times[1], known=len(obs), forward=total("forward_checks"),
                source_forward=total("source_forward_checks"), generated=total("generated"),
                kept=total("kept"), bindings=sum(o.result.bindings for o in obs),
                build=total("build_checks"), proof=total("proof_checks"),
                rebuilds=sum(o.source_forward_mode == "rebuild" for o in obs),
                prepare=total("prepare_ms"), select=total("select_ms"), bfs=total("bfs_ms"),
                verify=total("verify_ms"))


def details(key, frames, times, obs):
    for i, (r, elapsed, o) in enumerate(zip(frames, times, obs, strict=True)):
        yield dict(**key, step=i, label=r.label, status=o.result.status, length=len(o.result.plan),
                   total=elapsed, planner=o.forward_mode, source=o.source_forward_mode,
                   forward=o.forward_checks, source_forward=o.source_forward_checks,
                   invalidated=o.forward_removed, facts=o.forward_facts, source_facts=o.source_forward_facts,
                   generated=o.generated, kept=o.kept, source_rules=o.proof_rules,
                   bindings=o.result.bindings, build=o.build_checks, proof=o.proof_checks,
                   select=o.select_ms, verify=o.verify_ms)


def trials(out, memory=False):
    summary, detail = [], {f: [] for f in FAMILIES}
    for seed, order in (BLOCKS[:1] if memory else BLOCKS):
        for f in FAMILIES:
            for n in SIZES:
                model, frames = sequence(f, n, seed)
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
                    validate(frames, obs)
                    if f == "dormant" and n == 1000:
                        k = 998 if arm == "backward" else 7
                        require((obs[1].kept, obs[1].proof_rules) == (k, k), "boundary")
                    if memory:
                        summary.append(dict(**key, peak_bytes=peak))
                    else:
                        summary.append(summarize(key, ms, times, obs))
                        if n == 1000:
                            detail[f].extend(details(key, frames, times, obs))
        print("peaks" if memory else "timed", seed, flush=True)
    if memory:
        _write(out / "peaks.csv", summary)
    else:
        _write(out / "times.csv", summary)
        for family, rows in detail.items():
            _write(out / f"{family}.csv", rows)


def checks(out):
    records = []
    m, frames = guarded()
    for arm in BLOCKS[0][1]:
        _, times, obs = run(m, frames, arm)
        validate(frames, obs)
        records.extend(details(dict(arm=arm), frames, times, obs))
    _write(out / "guarded.csv", records)
    _write(out / "recovery.csv", [recovery(seed) for seed, _ in BLOCKS])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--part", choices=("all", "audit", "timing", "memory"), default="all")
    args = parser.parse_args()
    folder = args.out
    folder.mkdir(parents=True, exist_ok=True)
    _write(folder / "environment.csv", [dict(python=platform.python_version(), system=platform.system(),
                                             machine=platform.machine(), hash_seed=os.getenv("PYTHONHASHSEED"))])
    if args.part in ("all", "audit"):
        audit(folder)
    if args.part in ("all", "timing"):
        trials(folder)
        checks(folder)
    if args.part in ("all", "memory"):
        trials(folder, memory=True)
