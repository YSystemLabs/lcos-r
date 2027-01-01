#!/usr/bin/env python3
"""Supplementary switching trial. Keep probes in the same clocks and budgets."""
import argparse
from collections import Counter
import gc
import os
from pathlib import Path
import platform
import sys
import tracemalloc

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.run_reach import run, summarize, validate
from src.core.reference import Reference
from src.experiment.early_audit import distance, packing_length
from src.experiment.p1 import _write, check
from src.experiment.p15 import source_model
from src.experiment.p15_cases import heldout
from src.experiment.p2_audit import require
from src.experiment.p2_cases import switches, worlds
from src.experiment.partial_cases import attachments
from src.experiment.reach_cases import BUDGETS, guarded
from src.experiment.reach_switch_cases import BLOCKS, DESIGNS, workload
from src.experiment.transfer_cases import graphs
from src.rewrite.reachability import ReachabilitySession


def observe(model, task, obs, counts, oracle=None, *, cap=None):
    check(task, obs)
    w = Reference.capture(model, task).interpreter()
    require(not obs.cache_hit, "unexpected reuse")
    if cap is None:
        require("bypass" not in (obs.forward_mode, obs.source_forward_mode), "unexpected bypass")
    else:
        require(max(obs.forward_checks, obs.source_forward_checks) <= cap, "side exceeded cap")
    if oracle:
        require(oracle(w) == task.get("expected_length"), "length oracle")
    if obs.result.status == "verified":
        w.replay(obs.result.plan)
        require(obs.proof_status == "minimum_proved", "missing minimum")
    else:
        require(obs.proof_status == "support_proved", "missing exhaustion")
    counts.update(cases=1, positive=int(obs.result.status == "verified"),
                  negative=int(obs.result.status == "unsolvable"),
                  planner_skip=int(obs.forward_mode == "backward"),
                  source_skip=int(obs.source_forward_mode == "backward"))


def audit(arm="auto", *, cap=None):
    model, old = source_model()
    for group, m, tasks in (("old", model, old), ("heldout", model, heldout()),
                            ("switch", switches(), worlds())):
        solver, counts = ReachabilitySession(m, arm), Counter()
        for task in tasks:
            rev = solver.load(task)
            observe(m, task, solver.plan(rev, **BUDGETS), counts, cap=cap)
        yield dict(group=group, **counts)
    for group, pairs in (("attachments", ((m, task) for m, _, task in attachments())),
                         ("directed", graphs())):
        counts = Counter()
        for i, (m, task) in enumerate(pairs):
            current = set(task["init"])
            if i == 0:
                solver = ReachabilitySession(m, arm)
                rev = solver.load(task)
            else:
                rev = solver.apply(rev, add=current - previous, remove=previous - current)
            previous = current
            observe(m, task, solver.plan(rev, **BUDGETS), counts, distance, cap=cap)
        yield dict(group=group, **counts)
    m, frames = guarded()
    counts = Counter()
    _, _, obs = run(m, frames, arm)
    validate(frames, obs)
    for row, o in zip(frames, obs, strict=True):
        observe(m, row.expected(), o, counts, cap=cap)
    yield dict(group="guarded", **counts)


def trial(out, memory=False):
    summary, details, cases = [], [], []
    for seed, order in (BLOCKS[:1] if memory else BLOCKS):
        for family, n in DESIGNS:
            model, frames = workload(family, n, seed)
            block = dict(family=family, size=n, seed=seed)
            for slot, arm in enumerate(order):
                key = dict(**block, slot=slot, arm=arm)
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
                if memory:
                    summary.append(dict(**key, peak_bytes=peak))
                    continue
                summary.append(dict(**summarize(key, ms, times, obs),
                                    planner_skip=sum(o.forward_mode == "backward" for o in obs),
                                    source_skip=sum(o.source_forward_mode == "backward" for o in obs),
                                    probe_generated=sum(o.probe_generated for o in obs),
                                    probe_checks=sum(o.probe_checks for o in obs)))
                if arm != "auto":
                    continue
                counts = Counter()
                oracle = packing_length if family == "packing" else distance
                for i, (row, elapsed, o) in enumerate(zip(frames, times, obs, strict=True)):
                    observe(model, row.expected(), o, counts, oracle)
                    details.append(dict(**block, step=i, label=row.label, status=o.result.status,
                                        length=len(o.result.plan), total=elapsed,
                                        planner=o.forward_mode, source=o.source_forward_mode,
                                        kept=o.kept, source_rules=o.proof_rules, generated=o.generated,
                                        build=o.build_checks, probe_generated=o.probe_generated,
                                        probe_checks=o.probe_checks))
                cases.append(dict(**block, **counts))
        print("peaks" if memory else "timed", seed, flush=True)
    if not memory:
        _write(out / "auto.csv", details)
        _write(out / "trials.csv", cases)
    _write(out / ("peaks.csv" if memory else "times.csv"), summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    folder = parser.parse_args().out
    folder.mkdir(parents=True, exist_ok=True)
    _write(folder / "environment.csv", [dict(python=platform.python_version(), system=platform.system(),
                                             machine=platform.machine(), hash_seed=os.getenv("PYTHONHASHSEED"))])
    _write(folder / "prior.csv", list(audit()))
    trial(folder)
    trial(folder, memory=True)
