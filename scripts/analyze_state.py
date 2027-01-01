#!/usr/bin/env python3
"""Recalculate state-size effects from two paired runs."""
from pathlib import Path
from statistics import median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.analyze_early import keyed, read
from src.experiment.early_cases import BLOCKS, JOBS
from src.experiment.p2_audit import require


def pair(left, right):
    ratios = [float(a["total"]) / float(b["total"]) for a, b in zip(left, right, strict=True)]
    return median(ratios), sum(r < 1 for r in ratios)


def analyze(folder):
    print(folder, read(folder, "environment"))
    counts = {g: int(r["identical"]) for (g,), r in
              keyed(read(folder, "regression"), ["group"]).items()}
    require(counts == dict(old=71, heldout=32, switch=312, attachments=256, directed=4096,
                           signal=90, packing=54), "trace audit")
    keys = ["family", "background", "seed", "arm"]
    times = keyed(read(folder, "times"), keys)
    peaks = keyed(read(folder, "peaks"), keys)
    ratios = {}
    for family in JOBS:
        for background in ("1", "0"):
            data = {a: [] for a in ("join", "early", "compact")}
            memory = {}
            for i, (seed, order) in enumerate(BLOCKS):
                for slot, choice in enumerate(order):
                    arm = "compact" if choice == "product" else choice
                    key = (family, background, str(seed), arm)
                    row = times.pop(key)
                    require(int(row["slot"]) == slot and float(row["total"]) > 0, "timing")
                    data[arm].append(row)
                    if i == 0:
                        memory[arm] = int(peaks.pop(key)["peak_bytes"]) / 2**20
                a, b = data["early"][-1], data["compact"][-1]
                require(all(a[k] == b[k] for k in ("init", "kept", "expanded", "bindings",
                                                   "verify_checks")), "changed counts")
                require(int(b["retained"]) <= int(a["retained"]) == int(a["init"]), "fact count")
            joined, early, compact = data.values()
            value, wins = pair(compact, early)
            peak = memory["compact"] / memory["early"]
            ratios[family, background] = value, wins, peak
            print(f"{family} background={background} compact/early {value:.4f} ({wins}/6)"
                  f"  peak ratio {peak:.4f}  early/join {pair(early, joined)[0]:.4f}")
            for arm, rows in data.items():
                values = [median(float(r[k]) for r in rows) for k in ("total", "select", "bfs")]
                print(f"  {arm:7} {rows[0]['init']}->{rows[0]['retained']}  total, select, BFS (ms)",
                      *(round(v, 3) for v in values), f"peak {memory[arm]:.3f} MiB")
    require(not times and not peaks, "unexpected records")
    value, wins, peak = ratios["packing", "1"]
    delta = ratios["packing", "0"][0] - value
    return dict(cost=value <= 0.90 and wins >= 5 and peak <= 0.70, background=delta >= 0.10)


if __name__ == "__main__":
    if not sys.argv[1:]:
        raise SystemExit("provide result directories")
    answers = [analyze(Path(x)) for x in sys.argv[1:]]
    if len(answers) == 2:
        print("both runs", {k: all(a[k] for a in answers) for k in answers[0]})
