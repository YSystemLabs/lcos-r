#!/usr/bin/env python3
"""Exploratory negative-only stress test. Separate from the preregistered decision."""
from pathlib import Path
from random import Random
from statistics import median
import argparse
import gc
import sys
from time import perf_counter_ns

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.analyze_transfer import blocks, ratio, read
from src.core import SemanticSignature
from src.experiment.p1 import _write
from src.experiment.p1_cases import case
from src.experiment.p2_audit import compare, require
from src.experiment.p2x_audit import _oracle
from src.experiment.partial_audit import shadow
from src.experiment.partial_cases import DEPTH, SEEDS
from src.experiment.transfer_cases import _action, _pred, _rename
from src.rewrite.partial_transfer import PartialTransferPlanner
from src.rewrite.routing import RoutingSession

WIDTHS = (0, 2, 4, 6, 8, 9, 10)


def build(width, seed):
    m = SemanticSignature(S_t={"object": None, "rack": "object", "part": "object", "key": "object"})
    for n in ("approved", "checked", "packed"):
        _pred(m, n, "rack")
    for n in ("charged", "fault"):
        _pred(m, n, "key")
    _pred(m, "supports", "key rack")
    for n in ("approved", "checked"):
        _action(m, "mark_" + n, "k:key r:rack", "charged k, supports k r",
                f"!charged k, {n} r", "!fault k")
    required = ["approved r", "checked r"]
    for j in range(width):
        _pred(m, f"slot{j}", "part rack")
        _pred(m, f"made{j}", "rack")
        _action(m, f"prepare{j}", "x:part r:rack", f"slot{j} x r, !made{j} r", f"made{j} r")
        required.append(f"made{j} r")
    _action(m, "finish", "r:rack", ", ".join(required), "packed r")
    rng = Random(seed)
    tasks = []
    for i, n in enumerate((16, 100, 100)):
        # Keep the object type counts constant across preparation widths.
        objects = ["r:rack", "k:key"] + [f"p{j}:part" for j in range(10)]
        objects.extend(f"z{j}:key" for j in range(n - 12))
        facts = ["supports k r", "charged k"] + [f"slot{j} p{j} r" for j in range(width)]
        facts.extend(f"charged z{j}" for j in range(n - 12))
        if i == 2:
            facts.extend(["supports z0 r", "fault z0"])
        t = case("query", "", " ".join(objects), ", ".join(facts), "packed r", None)
        pool = [f"v{i}_{j}" for j in range(n)]
        rng.shuffle(pool)
        tasks.append(_rename(t, dict(zip(t["objects"], pool)), rng))
    return m, tasks


def run(out):
    rows = []
    for width in WIDTHS:
        m, tasks = build(width, SEEDS[0])
        full = RoutingSession(m, "bound")
        direct = full.plan(tasks[1], max_depth=DEPTH)
        require(direct.result.status in ("unsolvable", "verification_limit"), direct.result.status)
        for b, seed in enumerate(SEEDS):
            m, tasks = build(width, seed)
            gc.collect()
            arms = ("rebuild", "reuse") if b % 2 == 0 else ("reuse", "rebuild")
            results = {}
            for arm in arms:
                start = perf_counter_ns()
                planner = PartialTransferPlanner(reuse=arm == "reuse")
                planner.update(m)
                obs = [planner.plan(t, max_depth=DEPTH) for t in tasks]
                total = (perf_counter_ns() - start) / 1e6
                results[arm] = planner, obs
                rows.append(dict(width=width, block=b, seed=seed, arm=arm,
                                 total=total, verify=sum(o.verify_ms for o in obs),
                                 match=sum(o.match_ms for o in obs), states=obs[0].proof_states,
                                 checks=sum(o.proof_checks for o in obs), full=direct.result.status,
                                 hits=sum(bool(o.cache_hit) for o in obs)))
            for i, task in enumerate(tasks):
                obs = results["reuse"][1][i]
                compare(task, results["rebuild"][1][i], obs)
                require(bool(obs.cache_hit) == bool(i) and obs.proof_states == 3 * 2**width, "changed graph")
                shadow(results["reuse"][0], m, task, obs)
                if b == 0:
                    _oracle(m, task, obs)
        print("checked width", width, flush=True)
    _write(out / "cost.csv", rows)


def report(out):
    data = read(out, "cost")
    require(len(data) == len(WIDTHS) * len(SEEDS) * 2, "incomplete")
    for width in WIDTHS:
        rows = [r for r in data if int(r["width"]) == width]
        rebuild, reuse = [blocks(rows, a) for a in ("rebuild", "reuse")]
        print(f"{width:2} states {rows[0]['states']:4} ms={median(rebuild):.3f}/{median(reuse):.3f} "
              f"ratio={ratio(reuse,rebuild):.4f} wins={sum(a < b for a,b in zip(reuse,rebuild))} "
              f"full={rows[0]['full']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    if args.run:
        args.out.mkdir(exist_ok=True, parents=True)
        run(args.out)
    report(args.out)
