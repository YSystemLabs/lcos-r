#!/usr/bin/env python3
"""Read-only reconstruction of the predeclared transfer gates from raw CSV."""
import argparse
from collections import Counter
import csv
from itertools import permutations, product
from pathlib import Path
from statistics import median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.experiment.transfer_cases import ARMS, FAMILIES, MODES, SEEDS


def check(ok, message):
    if not ok:
        raise ValueError(message)


def read(root, stem):
    with (root / (stem + ".csv")).open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def total(rows, field):
    return sum(int(r[field]) for r in rows)


def validate(root, rows, audits):
    designs = [*product(FAMILIES, MODES), ("prior0", "prior"), ("prior5", "prior")]
    expected = Counter((f, m, b, seed, i, a) for f, m in designs
                       for b, (seed, order) in enumerate(zip(SEEDS, permutations(ARMS), strict=True))
                       for i, a in enumerate(order))
    actual = Counter((r["family"], r["mode"], int(r["block"]), int(r["seed"]), int(r["slot"]), r["arm"])
                     for r in rows)
    check(actual == expected, "incomplete timing grid")
    audit = {(r["family"], r["mode"], int(r["seed"])): r for r in audits}
    check(len(audit) == len(audits) == len(SEEDS) * len(FAMILIES) * len(MODES), "audit grid")
    for r in rows:
        check(float(r["total"]) > 0 and int(r["same"]) == 0, "duration or within-version hit")
        check(int(r["fallback"]) == 0, "unexpected proof fallback")
        if r["mode"] == "prior":
            check(int(r["calls"]) == 96 and int(r["verified"]) == 15, "old stream")
            continue
        ref = audit[r["family"], r["mode"], int(r["seed"])]
        check(int(r["calls"]) == int(ref["tasks"]) == 48 and int(r["verified"]) == 26, "workload")
        check(int(ref["negatives"]) == 22 and int(ref["hits"]) <= int(ref["possible"]), "audit")
        check(int(ref["possible"]) == (0 if r["mode"] == "novel" else 14), "opportunity count")
        if r["arm"] == "transfer":
            check(all(r[i] == ref[j] for i, j in (("cross", "hits"), ("moved", "moved"),
                                                  ("caps", "caps"), ("checks", "checks"))),
                  "timing disagrees with audit")
        else:
            check(int(r["cross"]) == (int(ref["exact"]) if r["arm"] == "keep" else 0), "baseline")
        check(int(r["fresh"]) + int(r["cross"]) == 22, "negative count")
    for name, n in (("prior", 192), ("examples", 576)):
        cases = read(root, name)
        check(len(cases) == n, name)
        for t in cases:
            check(t["status"] in ("unsolvable", "verified"), "unknown")
            if t["hit"]:
                check(t["status"] == "unsolvable" and int(t["possible"]) and int(t["rechecked"]) > 0,
                      "unsubstantiated hit")
    check(total(read(root, "regression"), "tasks") == 415, "old tasks")
    g, = read(root, "graphs")
    check(int(g["tasks"]) == 4096 and int(g["opportunities"]) == int(g["rechecked"]), "graph audit")
    print("graphs", g)


def blocks(rows, arm, field="total"):
    return [sum(float(r[field]) for r in rows if r["arm"] == arm and int(r["block"]) == b)
            for b in range(len(SEEDS))]


def ratio(left, right):
    return median(x / y for x, y in zip(left, right, strict=True))


def report(root):
    print(root, read(root, "environment")[0])
    rows, audits = read(root, "times"), read(root, "audit")
    validate(root, rows, audits)
    gate, guard = False, True
    for mode in (*MODES, "prior"):
        for group in (("all", *FAMILIES) if mode == "renamed" else ("all",)):
            sub = [r for r in rows if r["mode"] == mode and (group == "all" or r["family"] == group)]
            fresh, keep, transfer = [blocks(sub, a) for a in ARMS]
            best = list(map(min, fresh, keep))
            value = ratio(transfer, best)
            wins = sum(x < y for x, y in zip(transfer, best))
            if mode == "renamed" and group == "all":
                gate = value <= .90 and wins >= 5
            if mode in ("fixed", "novel"):
                guard &= value <= 1.10
            print(f"{mode:8} {group:6} ms={median(fresh):.3f}/{median(keep):.3f}/{median(transfer):.3f} "
                  f"ratio={value:.4f} vs_keep={ratio(transfer, keep):.4f} wins={wins} "
                  f"match={median(blocks(sub,'transfer','match')):.3f} "
                  f"checks={median(blocks(sub,'keep','checks')):.0f}/{median(blocks(sub,'transfer','checks')):.0f} "
                  f"moved={median(blocks(sub,'transfer','moved')):.0f}")
    primary = [r for r in audits if r["mode"] == "renamed"]
    coverage = total(primary, "moved") / total(primary, "possible")
    print("renamed", {k: total(primary, k) for k in
                      ("tasks", "negatives", "possible", "hits", "moved", "caps", "rechecked")})
    print("coverage / time / guard", round(coverage, 4), gate, guard)
    return coverage >= .95, gate, guard


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directories", nargs="+", type=Path)
    results = [report(path) for path in cli.parse_args().directories]
    if len(results) == 2:
        print("Both runs: coverage / time / guard", tuple(map(all, zip(*results))))
