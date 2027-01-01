#!/usr/bin/env python3
"""Recheck the optional shortest-plan experiment and its fault-injection coverage."""
from collections import Counter
from pathlib import Path
from statistics import median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.analyze_early import keyed, read
from src.experiment.incremental_cases import FAMILIES, SEEDS
from src.experiment.p2_audit import require


def analyze(out):
    print(out, read(out, "environment"))
    faults = keyed(read(out, "faults"), ["case"])
    counts = Counter()
    for key in [str(i) for i in range(256)] + ["original"]:
        r = faults.pop((key,))
        changed = key == "original" or int(key) & 129 == 129
        expected = "2" if changed else "3"
        require(r["plain"] == ("5" if key == "original" else "3"), "missing injection")
        require(r["oracle"] == r["checked"] == expected, "incorrect length")
        require(r["proof"] == ("minimum_repaired" if changed else "minimum_proved") and
                r["first"] == ("nonminimal" if changed else ""), "misclassified recovery")
        counts[r["proof"]] += 1
    regression = keyed(read(out, "regression"), ["group"])
    for name, size in (("old", 71), ("heldout", 32), ("switch", 312), ("directed", 4096)):
        r = regression.pop((name,))
        require(int(r["verified"]) + int(r["unsolvable"]) == size == int(r["cases"]) and
                int(r["unknown"]) == 0, ("incomplete", name))
    print(dict(counts), "4511 normal cases")
    keys = ["family", "seed", "strict"]
    times = keyed(read(out, "times"), keys)
    peaks = keyed(read(out, "peaks"), keys)
    for family in FAMILIES:
        baseline, strict, memory = [], [], []
        for i, seed in enumerate(SEEDS):
            for arm, rows in enumerate((baseline, strict)):
                key = (family, str(seed), str(arm))
                r = times.pop(key)
                require(int(r["slot"]) == (arm + i) % 2 and float(r["total"]) > 0, "order")
                require(int(r["proved"]) == arm * (7 if family == "signal" else 4), "count")
                rows.append(float(r["total"]))
                if i == 0:
                    memory.append(round(int(peaks.pop(key)["peak_bytes"]) / 2**20, 3))
        ratio = median(y / x for x, y in zip(baseline, strict, strict=True))
        print(f"{family} {median(baseline):.3f} -> {median(strict):.3f} ms  "
              f"paired ratio {ratio:.5f}  peak {memory} MiB")
    require(not any((faults, regression, times, peaks)), "surplus rows")


if __name__ == "__main__":
    if not sys.argv[1:]:
        raise SystemExit("provide result directories")
    for path in sys.argv[1:]:
        analyze(Path(path))
