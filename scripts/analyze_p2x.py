#!/usr/bin/env python3
"""Read-only reconstruction of paired P2 follow-up scores."""
import argparse
from collections import Counter
import csv
from itertools import product, permutations
from pathlib import Path
from statistics import median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.experiment.p2x_cases import (BLOCKS, FAMILIES, LOADS, MODES, ROUTES, UPDATES,
                                      WIDTHS, designs)


def read(out, name):
    with (out / (name + ".csv")).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def ensure(condition, message):
    if not condition:
        raise ValueError(message)


def cells(row):
    return row["family"], row["mode"], int(row["size"])


def streams(row):
    return int(row["width"]), int(row["load"])


def validate(rows, key, ids, arms):
    actual = Counter((key(r), int(r["block"]), int(r["slot"]), r["arm"]) for r in rows)
    expected = Counter((i, b, slot, arm) for i in ids for b, order in enumerate(permutations(arms))
                       for slot, arm in enumerate(order))
    ensure(actual == expected and all(float(r["total"]) > 0 for r in rows), "incomplete timing grid")


def values(rows, arm, field="total"):
    return [sum(float(r[field]) for r in rows if r["arm"] == arm and int(r["block"]) == b)
            for b in range(BLOCKS)]


def ratio(left, right):
    return median(x / y for x, y in zip(left, right))


def score(left, right):
    wins = sum(x < y for x, y in zip(left, right))
    value = ratio(left, right)
    return value, wins, value <= 0.9 and wins >= 5


def report(out):
    print(out, read(out, "environment")[0])
    prior, cases, history = [read(out, name) for name in ("prior", "cases", "history")]
    ensure(len(prior) == 415 and len(cases) == 180 and len(history) == 192, "audit size")
    for rows in (prior, cases, history):
        ensure(all(r["status"] in ("verified", "unsolvable") for r in rows), "unknown")
        print(len(rows), Counter(r["status"] for r in rows),
              "max oracle checks", max(int(r["source"]) for r in rows))
    routes = [r for f in FAMILIES for r in read(out, "route_" + f)]
    updates = read(out, "updates")
    validate(routes, cells, list(designs()), ROUTES)
    validate(updates, streams, product(WIDTHS, LOADS), UPDATES)
    split_safe = True
    for mode in ("all", *MODES):
        rows = [r for r in routes if mode == "all" or r["mode"] == mode]
        full, local, auto = [values(rows, a) for a in ROUTES]
        best = list(map(min, full, local))
        result, wins, passed = score(auto, best)
        if mode == "all":
            a_main = passed
        else:
            split_safe &= result <= 1.1
        wrong = skipped = 0
        regret = 0.0
        for case in cases:
            if not case["route"] or mode not in ("all", case["mode"]):
                continue
            fixed = {a: median(float(r["job" + case["job"]]) for r in rows
                               if cells(r) == cells(case) and r["arm"] == a) for a in ROUTES[:2]}
            chosen = fixed[case["route"]]
            skipped += int(case["route"] == "local")
            if chosen > 1.10 * min(fixed.values()):
                wrong += 1
                regret += chosen - min(fixed.values())
        print(f"A {mode:8} ms={median(full):.2f}/{median(local):.2f}/{median(auto):.2f} "
              f"ratio={result:.4f} wins={wins} local={skipped} wrong={wrong} regret={regret:.3f} "
              f"choice={median(values(rows, 'auto', 'choice')):.3f} "
              f"fallback={median(values(rows, 'auto', 'fallback')):.3f}")
    safe = True
    for load in LOADS:
        for width in (None, *WIDTHS):
            rows = [r for r in updates if int(r["load"]) == load
                    and (width is None or int(r["width"]) == width)]
            cold, keep, both = [values(rows, a) for a in UPDATES]
            result, wins, passed = score(both, cold)
            if width is None:
                if load == 6:
                    b_main = passed
                else:
                    safe &= result <= 1.10
            print(f"B {load:2}/{str(width):4} ms={median(cold):.2f}/{median(keep):.2f}/{median(both):.2f} "
                  f"ratio={result:.4f} wins={wins} keep/flush={ratio(keep,cold):.4f} "
                  f"both/keep={ratio(both,keep):.4f}")
            if load == 6 and width is not None:
                for arm in UPDATES:
                    print(arm, {k: round(median(values(rows, arm, k)), 3) for k in
                                ("setup", "query", "verify", "diff", "index", "cross", "same",
                                 "certified", "checks")})
    print("A main", a_main, "all subgroups within 10%", split_safe,
          "B main", b_main, "B load guard", safe)
    return a_main, split_safe, b_main and safe


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directories", nargs="+", type=Path)
    outcomes = [report(path) for path in parser.parse_args().directories]
    if len(outcomes) == 2:
        print("A main / A group guard / B gate", tuple(map(all, zip(*outcomes))))
