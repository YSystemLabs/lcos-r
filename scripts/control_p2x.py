#!/usr/bin/env python3
"""Post-protocol diagnostics. Do not use these data to change the primary gates."""
import argparse
from copy import deepcopy
import gc
from itertools import permutations, product
from pathlib import Path
from statistics import median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.experiment.p1 import _write
from src.experiment.p15 import source_model
from src.experiment.p15_cases import heldout
from src.experiment.p2_audit import compare, require
from src.experiment.p2x import _cell, _peak, _stream
from src.experiment.p2x_cases import DEPTH, ROUTES, UPDATES, WIDTHS, versions
from src.rewrite.routing import RoutingSession
from src.rewrite.versioned import VersionedPlanner
from scripts.analyze_p2x import read, score, values

ROTATE = {"fixed": (), "even": (0, 2, 4), "odd": (1, 3, 5), "all": range(6)}


def renamed(width, group):
    # One-to-one renaming within each task, identical types, guards and graph.
    for seq, (edit, model, tasks) in enumerate(versions(width)):
        for i in ROTATE[group]:
            task = tasks[i] = deepcopy(tasks[i])
            name = f"obj_{seq}"
            task["objects"] = {name: task["objects"]["x"]}
            for p in task["init"] + task["goal"]:
                p.args = [name if x == "x" else x for x in p.args]
        yield edit, model, tasks


def controls(out):
    model, old = source_model()
    groups = {"old": list(old), "heldout": list(heldout())}
    streams = {(w, name): list(renamed(w, name)) for w, name in product(WIDTHS, ROTATE)}
    for (width, name), stream in streams.items():
        solvers = [VersionedPlanner(a) for a in UPDATES]
        for _, m, tasks in stream:
            for s in solvers:
                s.update(m)
            source = RoutingSession(m, "bound")
            for i, t in enumerate(tasks):
                base = source.plan(t, max_depth=DEPTH)
                for s in solvers:
                    obs = s.plan(t, max_depth=DEPTH)
                    compare(t, base, obs)
                    require(not (i in ROTATE[name] and obs.cache_hit), "renamed task hit")
    routes = []
    updates = []
    for b, (a, u) in enumerate(zip(permutations(ROUTES), permutations(UPDATES))):
        gc.collect()
        for g, tasks in groups.items():
            for slot, arm in enumerate(a):
                row = _cell(model, tasks, arm, b)
                routes.append(dict(group=g, block=b, slot=slot, arm=arm,
                                   **{k: v for k, v in row.items() if not k.startswith("job")}))
        for (w, name), stream in streams.items():
            for slot, arm in enumerate(u):
                updates.append(dict(group=name, width=w, block=b, slot=slot, arm=arm,
                                    **_stream(stream, arm)))
    _write(out / "control_prior.csv", routes)
    _write(out / "control_churn.csv", updates)
    _write(out / "control_peaks.csv",
           [dict(group=g, width=w, arm=arm, peak_bytes=_peak(_stream, stream, arm))
            for (w, g), stream in streams.items() for arm in UPDATES])


def report(out):
    print(out)
    routes, updates = [read(out, "control_" + n) for n in ("prior", "churn")]
    require(len(routes) == 36 and len(updates) == 144, "incomplete controls")
    for g in ("old", "heldout"):
        full, local, auto = [values([r for r in routes if r["group"] == g], a) for a in ROUTES]
        print(g, [round(median(v), 3) for v in (full, local, auto)],
              "auto/best", score(auto, list(map(min, full, local)))[:2])
    for g in ROTATE:
        rows = [r for r in updates if r["group"] == g]
        cold, keep, both = [values(rows, a) for a in UPDATES]
        print(g, "cross", median(values(rows, "both", "cross")),
              "checks", median(values(rows, "both", "checks")),
              "both/flush", score(both, cold)[:2], "keep/flush", score(keep, cold)[:2])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    if args.run:
        args.out.mkdir(parents=True, exist_ok=True)
        controls(args.out)
    report(args.out)
