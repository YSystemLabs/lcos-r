#!/usr/bin/env python3
"""Exploratory sensitivity to symmetry, with a separate prebound workload control."""
import argparse
import gc
from itertools import permutations, product
from pathlib import Path
from random import Random
from statistics import median
import sys
from time import perf_counter_ns

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.analyze_transfer import blocks, ratio, read
from src.core import SemanticSignature
from src.experiment.p1 import _write, check
from src.experiment.p1_cases import case
from src.experiment.p2_audit import compare, require
from src.experiment.p2x_audit import _oracle
from src.experiment.transfer_audit import shadow
from src.experiment.transfer_cases import DEPTH, FAMILIES, SEEDS, _rename, _signal, stream
from src.rewrite.guided_transfer import GuidedTransferPlanner
from src.rewrite.routing import RoutingSession
from src.rewrite.transfer import TransferPlanner
from src.rewrite.versioned import VersionedPlanner

SIZES = (6, 8, 12, 16, 24, 32, 33)
SHAPES = ("split", "isolated")
OPTIONS = {"keep": lambda: VersionedPlanner("keep"),
           "transfer": TransferPlanner, "guided": GuidedTransferPlanner}


def rings(size, shape, seed):
    m = SemanticSignature(S_t={"object": None})
    _signal(m)
    names = [f"s{i:02}" for i in range(size)]
    half = size // 2
    if shape == "split":
        loops = [names[:half], names[half:]]
        target = names[half]
    elif shape == "isolated":
        loops = [names[2:]]
        target = names[1]
    else:
        raise ValueError(shape)
    init = ["seen " + names[0]]
    for group in loops:
        init.extend(f"link {x} {y}" for x, y in zip(group, group[1:] + group[:1]))
    t = case("query", "", " ".join(x + ":site" for x in names),
             ", ".join(init), "arrived " + target, None)
    rng = Random(seed)
    new = [f"v{i:02}" for i in range(size)]
    rng.shuffle(new)
    return m, t, _rename(t, dict(zip(names, new)), rng)


def stress(path):
    rows = []
    for b, (seed, order) in enumerate(zip(SEEDS, permutations(OPTIONS), strict=True)):
        for shape, n in product(SHAPES, SIZES):
            m, old, new = rings(n, shape, seed)
            gc.collect()
            results = {}
            for slot, arm in enumerate(order):
                start = perf_counter_ns()
                p = OPTIONS[arm]()
                p.update(m)
                cold = p.plan(old, max_depth=40)
                split = perf_counter_ns()
                obs = p.plan(new, max_depth=40)
                end = perf_counter_ns()
                check(old, cold)
                check(new, obs)
                results[arm] = p, obs
                rows.append(dict(block=b, shape=shape, size=n, slot=slot, arm=arm,
                                 total=(end-start)/1e6, warm=(end-split)/1e6,
                                 match=obs.match_ms, partial=obs.partial_checks,
                                 proposals=obs.proposals, cap=obs.match_limit,
                                 moved=int(bool(obs.transfer_map)), checks=obs.build_checks + obs.proof_checks))
            _oracle(m, new, results["keep"][1])
            for p, obs in results.values():
                compare(new, results["keep"][1], obs)
                if obs.cache_hit:
                    shadow(p._current, new, obs)
        print("rings", seed, flush=True)
    _write(path / "symmetry.csv", rows)


def repeated(family, seed, repeats):
    rng = Random(seed)
    for v, m, tasks in stream(family, "renamed", seed):
        batch = list(tasks)
        for j in range(1, repeats):
            for i, t in enumerate(tasks):
                fresh = [f"r{j}_{v}_{i}_{k}" for k in range(len(t["objects"]))]
                rng.shuffle(fresh)
                batch.append(_rename(t, dict(zip(t["objects"], fresh)), rng))
        yield v, m, batch


def bound_control(path, repeats=1):
    # Independent three-way comparison on the original inputs. Do not pool
    # these timings with the preregistered experiment.
    rows = []
    for b, (seed, order) in enumerate(zip(SEEDS, permutations(("bound", "transfer", "guided")), strict=True)):
        for family in FAMILIES:
            data = list(repeated(family, seed, repeats))
            gc.collect()
            for slot, arm in enumerate(order):
                times = hits = 0
                start = perf_counter_ns()
                if arm != "bound":
                    p = OPTIONS[arm]()
                for _, model, tasks in data:
                    if arm == "bound":
                        p = RoutingSession(model, "bound")
                    else:
                        p.update(model)
                    obs = [p.plan(t, max_depth=DEPTH) for t in tasks]
                    times += perf_counter_ns() - start
                    for t, o in zip(tasks, obs, strict=True):
                        check(t, o)
                        if o.transfer_map:
                            hits += 1
                            shadow(p._current, t, o)
                    start = perf_counter_ns()
                rows.append(dict(block=b, seed=seed, family=family, slot=slot, arm=arm, total=times/1e6))
                if repeats > 1:
                    rows[-1].update(repeats=repeats, hits=hits)
    if repeats == 1:
        _write(path / "bound.csv", rows)
    return rows


def reuse_control(path):
    _write(path / "repeated.csv", [row for k in (2, 4, 8) for row in bound_control(path, k)])


def compare_rings(path):
    """Supplemental strong baseline. Report both requests together as well as the second."""
    rows = []
    for block, seed in enumerate(SEEDS):
        order = ("bound", "guided") if block % 2 == 0 else ("guided", "bound")
        for shape, n in product(SHAPES, SIZES):
            m, old, new = rings(n, shape, seed)
            gc.collect()
            results = {}
            for slot, arm in enumerate(order):
                start = perf_counter_ns()
                if arm == "bound":
                    p = RoutingSession(m, "bound")
                else:
                    p = GuidedTransferPlanner()
                    p.update(m)
                a = p.plan(old, max_depth=40)
                split = perf_counter_ns()
                b = p.plan(new, max_depth=40)
                end = perf_counter_ns()
                results[arm] = (a, b)
                rows.append(dict(block=block, shape=shape, size=n, slot=slot, arm=arm,
                                 total=(end-start)/1e6, warm=(end-split)/1e6,
                                 moved=int(bool(b.transfer_map))))
            compare(old, results["bound"][0], results["guided"][0])
            compare(new, results["bound"][1], results["guided"][1])
    _write(path / "ring_bound.csv", rows)


def report(path):
    rows = read(path, "symmetry")
    require(len(rows) == len(SHAPES) * len(SIZES) * 18, "missing symmetry measurements")
    for shape, n in product(SHAPES, SIZES):
        sub = [r for r in rows if r["shape"] == shape and int(r["size"]) == n]
        moved = [sum(int(r["moved"]) for r in sub if r["arm"] == a) for a in OPTIONS]
        keep, original, guided = [blocks(sub, a, "warm") for a in OPTIONS]
        print(f"{shape:8} n={n:2} hits={moved[1:]}, warm ms={median(keep):.2f}/"
              f"{median(original):.2f}/{median(guided):.2f} guided/keep={ratio(guided,keep):.3f}")
    rows = read(path, "bound")
    require(len(rows) == 54, "missing prebound measurements")
    for group in ("all", *FAMILIES):
        sub = [r for r in rows if group == "all" or r["family"] == group]
        base, original, guided = [blocks(sub, a) for a in ("bound", "transfer", "guided")]
        print(f"{group:6} transfer/bound={ratio(original,base):.4f} guided/bound={ratio(guided,base):.4f}")


    if (path / "ring_bound.csv").exists():
        pairs = read(path, "ring_bound")
        require(len(pairs) == len(SHAPES) * len(SIZES) * 12, "missing ring baseline")
        for shape, n in product(SHAPES, SIZES):
            sub = [r for r in pairs if r["shape"] == shape and int(r["size"]) == n]
            ratios = [ratio(blocks(sub, "guided", k), blocks(sub, "bound", k)) for k in ("warm", "total")]
            print(f"vs bound {shape:8} {n:2} warm={ratios[0]:.3f} total={ratios[1]:.3f}")

    if (path / "repeated.csv").exists():
        extra = read(path, "repeated")
        require(len(extra) == 162, "missing repeated trials")
        for count in (2, 4, 8):
            sub = [r for r in extra if int(r["repeats"]) == count]
            base, original, guided = [blocks(sub, a) for a in ("bound", "transfer", "guided")]
            hits = blocks(sub, "transfer", "hits")
            require(all(x == 3 * (22 * count - 8) for x in hits), "missed recurrence")
            print(f"{count} rounds: hits={int(hits[0])} transfer/bound={ratio(original,base):.4f} "
                  f"guided/bound={ratio(guided,base):.4f} wins={sum(t < b for t,b in zip(original,base))}")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out", type=Path)
    cli.add_argument("--run", action="store_true")
    cli.add_argument("--reuse", action="store_true")
    cli.add_argument("--pairs", action="store_true")
    args = cli.parse_args()
    if args.run:
        args.out.mkdir(exist_ok=True, parents=True)
        stress(args.out)
        bound_control(args.out)
    if args.reuse:
        reuse_control(args.out)
    if args.pairs:
        compare_rings(args.out)
    report(args.out)
