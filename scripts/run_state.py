#!/usr/bin/env python3
"""Supplementary state projection experiment. No changes to the primary measurements."""
import argparse
from collections import Counter
import gc
import os
from pathlib import Path
import platform
import sys
from time import perf_counter_ns
import tracemalloc

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.experiment.early_cases import BLOCKS, JOBS, LIMITS, SIZES, workload
from src.experiment.p1 import _write, check
from src.experiment.p15 import source_model
from src.experiment.p15_cases import heldout
from src.experiment.p2_audit import require
from src.experiment.p2_cases import switches, worlds
from src.experiment.partial_cases import attachments
from src.experiment.state_cases import inputs
from src.experiment.transfer_cases import graphs
from src.rewrite.early import CompactSession, EarlySession


def trace(o):
    r = o.result
    return (r.status, r.plan, r.bindings, r.expanded, o.generated, o.kept, o.active_objects,
            o.proof_status, o.build_checks, o.proof_checks, o.dfs_checks, o.initial_facts)


def same(tasks, full, compact):
    for t, a, b in zip(tasks, full, compact, strict=True):
        check(t, a)
        check(t, b)
        require(trace(a) == trace(b), ("changed search or verification", t["name"]))
        require(b.search_facts <= a.search_facts == a.initial_facts, "state size")


def regression():
    m, old = source_model()
    groups = [("old", m, old), ("heldout", m, heldout()), ("switch", switches(), worlds())]
    for family in JOBS:
        for n in SIZES:
            for seed, _ in BLOCKS:
                groups.append((family, *workload(family, n, seed)))
    for group, model, tasks in groups:
        early, compact = EarlySession(model), CompactSession(model)
        for t in tasks:
            yield group, t, early, compact
    for group, pairs in (("attachments", ((m, t) for m, _, t in attachments())),
                         ("directed", graphs())):
        before = None
        for model, task in pairs:
            if model is not before:
                before = model
                early, compact = EarlySession(model), CompactSession(model)
            yield group, task, early, compact


def audit(out):
    counts, smaller = Counter(), Counter()
    for group, task, early, compact in regression():
        a, b = early.plan(task, **LIMITS), compact.plan(task, **LIMITS)
        same([task], [a], [b])
        counts[group] += 1
        smaller[group] += int(a.search_facts > b.search_facts)
    _write(out / "regression.csv",
           [dict(group=g, identical=n, smaller=smaller[g]) for g, n in counts.items()])
    print("trace checks", counts, flush=True)


def measure(model, tasks, arm):
    start = perf_counter_ns()
    solver = CompactSession(model) if arm == "compact" else EarlySession(model, arm)
    ready = perf_counter_ns()
    obs = [solver.plan(t, **LIMITS) for t in tasks]
    total = (perf_counter_ns() - start) / 1e6
    stats = dict(total=total, setup=(ready - start) / 1e6, prepare=sum(o.prepare_ms for o in obs),
                 select=sum(o.select_ms for o in obs), bfs=sum(o.bfs_ms for o in obs),
                 verify=sum(o.verify_ms for o in obs))
    return stats, obs


def trials(out, memory=False):
    rows = []
    for seed, order in (BLOCKS[:1] if memory else BLOCKS):
        for family in JOBS:
            for background in (True, False):
                m, tasks = inputs(family, seed, background)
                results = {}
                for slot, choice in enumerate(order):
                    arm = "compact" if choice == "product" else choice
                    key = dict(family=family, background=int(background), seed=seed, slot=slot, arm=arm)
                    gc.collect()
                    if memory:
                        tracemalloc.start()
                    try:
                        times, obs = measure(m, tasks, arm)
                        if memory:
                            peak = tracemalloc.get_traced_memory()[1]
                    finally:
                        if memory:
                            tracemalloc.stop()
                    results[arm] = obs
                    for t, o in zip(tasks, obs, strict=True):
                        check(t, o)
                    if memory:
                        rows.append(dict(**key, peak_bytes=peak))
                    else:
                        rows.append(dict(**key, **times, init=obs[0].initial_facts,
                                         retained=obs[0].search_facts, kept=obs[0].kept,
                                         expanded=sum(o.result.expanded for o in obs),
                                         bindings=sum(o.result.bindings for o in obs),
                                         verify_checks=sum(o.build_checks + o.proof_checks + o.dfs_checks
                                                           for o in obs)))
                same(tasks, results["early"], results["compact"])
        print("peak" if memory else "timed", seed, flush=True)
    _write(out / ("peaks.csv" if memory else "times.csv"), rows)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", required=True, type=Path)
    folder = cli.parse_args().out
    folder.mkdir(parents=True, exist_ok=True)
    _write(folder / "environment.csv", [dict(python=platform.python_version(),
                                             machine=platform.machine(), system=platform.system(),
                                             hash_seed=os.getenv("PYTHONHASHSEED", "random"))])
    audit(folder)
    trials(folder)
    trials(folder, memory=True)
