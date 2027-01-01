#!/usr/bin/env python3
"""Post hoc sensitivity to a single insertion. No effect on the preregistered tests."""
import argparse
import gc
from pathlib import Path
from statistics import median
import sys
from time import perf_counter_ns

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.core import Predicate
from src.core.reference import Reference
from src.experiment.early_audit import distance
from src.experiment.incremental_cases import LIMITS, SEEDS, SIZES, stream
from src.experiment.p1 import _write, check
from src.experiment.p2_audit import require
from src.rewrite.incremental import IncrementalSession


def trial(size, seed, linked):
    model, frames = stream("signal", size, seed)
    frame = frames[0]
    task = frame.task
    target = next(p.args[0] for p in task["goal"] if not p.negated)
    z1, z0 = frames[1].update["add"][0].args
    successors = {p.args[0]: p.args[1] for p in task["init"] if p.name == "link"}
    end = z1
    while end in successors:
        end = successors[end]
    edge = Predicate("link", [end, target if linked else z0])
    changed = dict(task, init=task["init"] + [edge])
    require(distance(Reference.capture(model, changed).interpreter()) is None, "changed outcome")
    solver = IncrementalSession(model)
    head = solver.load(task)
    check(frame.expected(), solver.plan(head, **LIMITS))
    gc.collect()
    start = perf_counter_ns()
    head = solver.apply(head, add=[edge])
    o = solver.plan(head, **LIMITS)
    ms = (perf_counter_ns() - start) / 1e6
    check(frame.expected(), o)
    require(o.route == "delta" and o.kept == (size - 2 if linked else 7), "dependency count")
    head = solver.apply(head, remove=[edge])
    restored = solver.plan(head, **LIMITS)
    check(frame.expected(), restored)
    require(restored.kept == 7 and restored.build_checks == 14, "did not shrink after deletion")
    return dict(size=size, seed=seed, linked=int(linked), kept=o.kept, build=o.build_checks,
                proof=o.proof_checks, expanded=o.result.expanded, total_ms=ms,
                select=o.select_ms, verify=o.verify_ms, restored=restored.kept)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    out = parser.parse_args().out
    out.mkdir(parents=True, exist_ok=True)
    for n in SIZES:
        rows = [trial(n, seed, flag) for i, seed in enumerate(SEEDS)
                for flag in ((True, False) if i % 2 else (False, True))]
        _write(out / f"boundary_{n}.csv", rows)
        for flag in (0, 1):
            group = [r for r in rows if r["linked"] == flag]
            print(n, flag, {k: round(median(r[k] for r in group), 4) for k in
                            ("kept", "build", "proof", "total_ms", "select", "verify")})
