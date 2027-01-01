#!/usr/bin/env python3
"""Separate, post-counterexample experiment. Do not combine these times with the five arms."""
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
from src.core.reference import Reference
from src.experiment.early_audit import distance
from src.experiment.incremental_audit import drop_shortcut, equivalent
from src.experiment.incremental_cases import FAMILIES, LIMITS, SEEDS, stream
from src.experiment.p1 import _write, check
from src.experiment.p15 import source_model
from src.experiment.p15_cases import heldout
from src.experiment.p2_audit import require
from src.experiment.p2_cases import switches, worlds
from src.experiment.partial_cases import attachments
from src.experiment.transfer_cases import graphs
from src.rewrite.incremental import IncrementalSession


def damage(model, task, minimum, sabotage):
    answers = []
    world = Reference.capture(model, task).interpreter()
    require(minimum == distance(world), "distance oracle")
    for strict in (False, True):
        session = IncrementalSession(model, require_shortest=strict)
        rev = session.load(task)
        before = session.plan(rev, **LIMITS)
        require(len(before.result.plan) == minimum and before.result.status == "verified", "cold")
        sabotage(session)
        o = session.plan(rev, **LIMITS)
        require(o.result.status == "verified", o)
        world.replay(o.result.plan)
        answers.append(o)
    plain, checked = answers
    require(len(checked.result.plan) == minimum, "missed shortcut")
    changed = len(plain.result.plan) != minimum
    require((checked.proof_status == "minimum_repaired") == changed, "bad repair")
    return dict(plain=len(plain.result.plan), checked=len(checked.result.plan), oracle=minimum,
                proof=checked.proof_status, first=checked.primary_failure)


def corruptions():
    for mask, (m, _, t) in enumerate(attachments()):
        task = dict(t, goal=[p for p in t["goal"] if not p.negated])
        minimum = 2 if mask & 1 and mask & 128 else 3

        def hide(solver):
            for p in task["init"]:
                if p.name == "link" and "z" in p.args:
                    solver._engine.planning._write(p.name, tuple(p.args), False)

        row = damage(m, task, minimum, hide)
        require(row["plain"] == 3, "injection failed")
        yield dict(case=str(mask), **row)
    model, frames = stream("signal", 10, SEEDS[0])
    row = damage(model, frames[8].task, 2, lambda s: drop_shortcut(s, frames[8], frames[7]))
    require(row["plain"] == 5, "original fault missing")
    yield dict(case="original", **row)


def probes(group, pairs):
    previous, counts = None, Counter()
    for model, t in pairs:
        if model is not previous:
            previous, solver = model, IncrementalSession(model, require_shortest=True)
        o = solver.plan(solver.load(t), **LIMITS)
        counts["cases"] += 1
        counts["checks"] += o.build_checks + o.proof_checks + o.dfs_checks
        if o.result.status in ("uncertified", "verification_limit"):
            counts["unknown"] += 1
        else:
            check(t, o)
            if o.result.status == "verified":
                require(o.proof_status == "minimum_proved", "missing proof")
                Reference.capture(model, t).interpreter().replay(o.result.plan)
            counts[o.result.status] += 1
    return dict(group=group, cases=counts["cases"], verified=counts["verified"],
                unsolvable=counts["unsolvable"], unknown=counts["unknown"], checks=counts["checks"])


def regression():
    model, old = source_model()
    for name, m, tasks in (("old", model, old), ("heldout", model, heldout()),
                           ("switch", switches(), worlds())):
        yield probes(name, ((m, t) for t in tasks))
    yield probes("directed", graphs())


def run(model, frames, strict):
    start = perf_counter_ns()
    solver = IncrementalSession(model, require_shortest=strict)
    observations = []
    for i, t in enumerate(frames):
        r = solver.apply(r, **t.update) if i else solver.load(t.task)
        observations.append(solver.plan(r, **LIMITS))
    return (perf_counter_ns() - start) / 1e6, observations


def costs(memory=False):
    for family in FAMILIES:
        for block, seed in enumerate(SEEDS[:1] if memory else SEEDS):
            m, frames = stream(family, 1000, seed)
            obs = {}
            for slot, strict in enumerate((True, False) if block % 2 else (False, True)):
                gc.collect()
                if memory:
                    tracemalloc.start()
                try:
                    ms, obs[strict] = run(m, frames, strict)
                    if memory:
                        peak = tracemalloc.get_traced_memory()[1]
                finally:
                    if memory:
                        tracemalloc.stop()
                key = dict(family=family, seed=seed, slot=slot, strict=int(strict))
                if memory:
                    yield dict(**key, peak_bytes=peak)
                else:
                    data = obs[strict]
                    yield dict(**key, total=ms, verify=sum(o.verify_ms for o in data),
                               proved=sum(o.proof_status == "minimum_proved" for o in data),
                               checks=sum(o.build_checks + o.proof_checks + o.dfs_checks for o in data))
            for t, left, right in zip(frames, obs[False], obs[True], strict=True):
                equivalent(t.expected(), left, right)
                if t.length is not None:
                    require(right.proof_status == "minimum_proved", "missing optimality check")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    out = parser.parse_args().out
    out.mkdir(parents=True, exist_ok=True)
    _write(out / "environment.csv", [dict(python=platform.python_version(),
                                          hash_seed=os.getenv("PYTHONHASHSEED", "random"))])
    for name, items in (("faults", corruptions()), ("regression", regression()),
                        ("times", costs()), ("peaks", costs(memory=True))):
        rows = list(items)
        print(name, len(rows), flush=True)
        _write(out / f"{name}.csv", rows)
