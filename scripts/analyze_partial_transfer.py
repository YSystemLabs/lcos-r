#!/usr/bin/env python3
"""Read-only reconstruction of local-transfer coverage and paired cost gates."""
from collections import Counter
from itertools import permutations, product
import argparse
from pathlib import Path
from statistics import median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.analyze_transfer import blocks, check, ratio, read, total
from src.experiment.partial_cases import ARMS, CORE, FAMILIES, JOBS, SEEDS, SIZES


def validate(path, times):
    audits = read(path, "trials")
    keys = [(int(r["seed"]), r["family"], int(r["size"]), r["job"]) for r in audits]
    check(Counter(keys) == Counter(product(SEEDS, FAMILIES, SIZES, JOBS + ("near", "shrink"))),
          "audit grid")
    for r in audits:
        live = r["job"] == "live"
        possible = r["job"] in ("grow", "blocked", "shrink")
        check(r["status"] == ("verified" if live else "unsolvable"), "verdict")
        check(int(r["steps"]) == (dict(signal=7, locks=2, packing=9)[r["family"]] if live else 0),
              "step count")
        check(r["forced"] == ("false_negative" if live else ""), "masked false negative")
        check(int(r["possible"]) == possible and int(r["hit"]) <= possible, "unjustified hit")
        check(live or (int(r["shadow"]) > 0 and int(r["oracle"]) > 0), "missing verification")
        if r["job"] in ("seed", "grow", "blocked", "shrink"):
            check(int(r["scope"]) == CORE[r["family"]], "unexpected support")
    expected = Counter((b, seed, f, n, slot, arm)
                       for b, (seed, order) in enumerate(zip(SEEDS, permutations(ARMS), strict=True))
                       for f, n in product(FAMILIES, SIZES) for slot, arm in enumerate(order))
    actual = Counter((int(r["block"]), int(r["seed"]), r["family"], int(r["size"]),
                      int(r["slot"]), r["arm"]) for r in times)
    check(actual == expected, "timing grid")
    detail = dict(zip(keys, audits))
    for r in times:
        check(float(r["total"]) > 0 and int(r["fallback"]) == 0, "timing failed")
        data = [detail[int(r["seed"]), r["family"], int(r["size"]), j] for j in JOBS]
        check(int(r["hits"]) == (total(data, "hit") if r["arm"] == "reuse" else 0), "hits")
        if r["arm"] != "bound":
            check(int(r["support"]) == total(data, "support"), "support work")
            check(int(r["steps"]) == total(data, "reused" if r["arm"] == "reuse" else "cold"),
                  "closure work")
    extra = read(path, "attachments")
    check(sorted(int(r["mask"]) for r in extra) == list(range(256)), "incomplete attachment grid")
    for r in extra:
        check(int(r["hit"]) == (int(r["mask"]) < 16), "attachment acceptance")
        check(r["status"] in ("unsolvable", "verified"), "unknown")
        check(r["forced"] == ("false_negative" if r["status"] == "verified" else ""), "attachment trap")
    check(total(read(path, "regression"), "cases") == 415, "regression")
    print("attachments", Counter((r["status"], r["hit"]) for r in extra))
    main = [r for r in audits if r["job"] in JOBS]
    print("primary", len(main), "hits", total(main, "hit"), "/", total(main, "possible"),
          "forced", sum(bool(r["forced"]) for r in main))
    return total(main, "hit") / total(main, "possible")


def report(path):
    print(path, read(path, "environment")[0])
    times = read(path, "times")
    coverage = validate(path, times)
    gates = [coverage >= .95]
    safe = True
    for group in ("all", *FAMILIES, *SIZES):
        rows = [r for r in times if group in ("all", r["family"], int(r["size"]))]
        bound, rebuild, reuse = [blocks(rows, arm) for arm in ARMS]
        vs_local, vs_full = ratio(reuse, rebuild), ratio(reuse, bound)
        wins = [sum(t < other for t, other in zip(reuse, base)) for base in (rebuild, bound)]
        if group == "all":
            gates.extend([vs_local <= .9 and wins[0] >= 5, vs_full <= .9 and wins[1] >= 5])
        else:
            safe &= vs_local <= 1.10
        print(f"{str(group):7} ms {median(bound):.3f}/{median(rebuild):.3f}/{median(reuse):.3f} "
              f"reuse/rebuild {vs_local:.4f} reuse/bound {vs_full:.4f} rebuild/bound {ratio(rebuild,bound):.4f} "
              f"wins {wins} match {median(blocks(rows,'reuse','match')):.3f} "
              f"steps {median(blocks(rows,'rebuild','steps')):.0f}/{median(blocks(rows,'reuse','steps')):.0f}")
    for family in FAMILIES:
        rows = [r for r in times if int(r["size"]) == 100 and r["family"] == family]
        print("100", family, {name: round(median(blocks(rows, "reuse", name)), 3) for name in
                              ("total", "verify", "support_ms", "match", "closure")})
    print("gates", *gates, safe)
    return (*gates, safe)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directories", nargs="+", type=Path)
    results = [report(d) for d in parser.parse_args().directories]
    if len(results) == 2:
        print("coverage / reuse vs rebuild / reuse vs bound / group guard", tuple(map(all, zip(*results))))
