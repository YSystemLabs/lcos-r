#!/usr/bin/env python3
"""Pair the predeclared streams by seed, verify coverage and compute lasting break-even."""
from pathlib import Path
from statistics import median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.analyze_early import keyed, read
from src.experiment.incremental_audit import designs
from src.experiment.incremental_cases import ARMS, FAMILIES, SEEDS, blocks, stream
from src.experiment.p2_audit import require


def mid(rows, field):
    return median(float(r[field]) for r in rows)


def pair(a, b, field="total"):
    q = [float(x[field]) / float(y[field]) for x, y in zip(a, b, strict=True)]
    return median(q), sum(r < 1 for r in q)


def crossover(a, b):
    # Request 1 is a cold load and query. Return the first lasting prefix.
    slower = [i + 1 for i in range(13) if pair(a, b, f"t{i}")[0] >= 1]
    return "never" if 13 in slower else max(slower, default=0) + 1


def analyze(out):
    print(out, read(out, "environment"))
    keys = ["family", "size", "background", "seed"]
    arm_keys = keys + ["arm"]
    times = keyed(read(out, "times"), arm_keys)
    prefixes = keyed([row for f in FAMILIES for row in read(out, f"prefix_{f}")], arm_keys)
    trials = keyed(read(out, "trials"), keys)
    peaks = keyed(read(out, "peaks"), arm_keys)
    details = keyed(read(out, "details"), arm_keys + ["step"])
    require({r["group"]: int(r["cases"]) for r in read(out, "regression")} ==
            dict(old=71, heldout=32, switch=312, attachments=256), "regression")
    repairs = keyed(read(out, "recovery"), ["family", "seed"])
    verdict = {}
    for family, size, bg in designs():
        batches = {a: [] for a in ARMS}
        cumulative = {a: [] for a in ARMS}
        memory = {}
        for seed, order in blocks():
            key = family, str(size), str(int(bg)), str(seed)
            audit = trials.pop(key)
            require(int(audit["verified"]) + int(audit["negative"]) == int(audit["cases"]) == 13,
                    "bad audit coverage")
            if size == 1000 and bg and seed == SEEDS[0]:
                _, frames = stream(family, size, seed)
            for slot, arm in enumerate(order):
                ak = key + (arm,)
                row, pre = times.pop(ak), prefixes.pop(ak)
                require(int(row["known"]) == 13 and int(row["slot"]) == int(pre["slot"]) == slot,
                        "coverage/order")
                require(int(row["rebuilds"]) == (13 if arm in ("full", "fresh") else 1),
                        "unexpected rebuild")
                require(pre["t0"] == row["cold"] and pre["t12"] == row["total"] and
                        all(float(pre[f"t{i}"]) < float(pre[f"t{i+1}"]) for i in range(12)),
                        "invalid prefix")
                batches[arm].append(row)
                cumulative[arm].append(pre)
                if seed == SEEDS[0]:
                    memory[arm] = int(peaks.pop(ak)["peak_bytes"]) / 2**20
                    if size == 1000 and bg:
                        for i, frame in enumerate(frames):
                            o = details.pop(ak + (str(i),))
                            require(o["job"] == frame.label and int(o["steps"]) == (frame.length or 0)
                                    and o["status"] == frame.expected()["expected_status"], "detail")
            for field in ("bindings", "proof", "dfs"):
                require(len({a[-1][field] for a in batches.values()}) == 1, "changed counts")
        print(f"{family} n={size} background={int(bg)}")
        passing = True
        for arm in ARMS:
            a = batches[arm]
            print(f" {arm:7} total {mid(a,'total'):8.3f} cold {mid(a,'cold'):7.3f}"
                  f" warm {mid(a,'hot'):7.3f} peak {memory[arm]:5.3f} build {mid(a,'build'):.0f}")
        for ref in ("full", "fresh", "input", "source"):
            q, wins = pair(batches["both"], batches[ref])
            threshold = crossover(cumulative["both"], cumulative[ref])
            print(f" both/{ref} {q:.5f} wins {wins}/10 sustained from request {threshold}")
            if ref in ("full", "fresh"):
                passing &= q <= 0.80 and wins >= 8
        if size == 1000 and bg:
            verdict[family] = passing
            rows = [repairs.pop((family, str(s))) for s in SEEDS]
            require(all((x["accepted"], x["rejected"], x["rebuilds"]) == ("5", "5", "4")
                        for x in rows), "recovery mismatch")
            print(f" recovery {mid(rows,'total_ms'):.3f} ms")
    require(not any((times, prefixes, trials, peaks, details, repairs)), "surplus rows")
    print("gate", verdict)
    return verdict


if __name__ == "__main__":
    if not sys.argv[1:]:
        raise SystemExit("provide result directories")
    runs = [analyze(Path(x)) for x in sys.argv[1:]]
    if len(runs) == 2:
        print("both runs", {f: all(r[f] for r in runs) for f in FAMILIES})
