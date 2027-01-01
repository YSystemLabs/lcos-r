#!/usr/bin/env python3
"""Verify raw coverage and evaluate the frozen switching thresholds."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.analyze_early import keyed, read
from scripts.analyze_incremental import mid, pair
from scripts.analyze_reach import outcome
from src.experiment.p2_audit import require
from src.experiment.reach_switch_cases import ARMS, BLOCKS, DESIGNS, workload


def check_counts(row, count):
    require(int(row["positive"]) + int(row["negative"]) == int(row["cases"]) == count,
            "case coverage")


def analyze(folder):
    print(folder, read(folder, "environment"))
    prior = keyed(read(folder, "prior"), ["group"])
    for name, n in dict(old=71, heldout=32, switch=312, attachments=256, directed=4096, guarded=6).items():
        check_counts(prior.pop((name,)), n)
    keys = ["family", "size", "seed"]
    cases = keyed(read(folder, "trials"), keys)
    times = keyed(read(folder, "times"), keys + ["arm"])
    peaks = keyed(read(folder, "peaks"), keys + ["arm"])
    details = keyed(read(folder, "auto"), keys + ["step"])
    gates = {}
    for f, n in DESIGNS:
        rows = {a: [] for a in ARMS}
        memory = {}
        for seed, order in BLOCKS:
            key = f, str(n), str(seed)
            trial = cases.pop(key)
            check_counts(trial, 13)
            _, frames = workload(f, n, seed)
            for slot, arm in enumerate(order):
                ak = key + (arm,)
                r = times.pop(ak)
                require(int(r["slot"]) == slot and r["known"] == "13" and float(r["total"]) > 0,
                        "order or coverage")
                require(abs(float(r["cold"]) + 12 * float(r["warm"]) - float(r["total"])) < 0.1,
                        "inconsistent clock")
                rows[arm].append(r)
                if seed == BLOCKS[0][0]:
                    memory[arm] = int(peaks.pop(ak)["peak_bytes"]) / 2**20
                if arm != "auto":
                    require(r["probe_generated"] == r["probe_checks"] == "0", "probe in baseline")
                    continue
                data = [details.pop(key + (str(i),)) for i in range(13)]
                for item, frame in zip(data, frames, strict=True):
                    outcome(frame, item)
                    require(0 <= int(item["probe_generated"]) <= min(int(item["generated"]), 16)
                            and 0 <= int(item["probe_checks"]) <= min(int(item["build"]), 32),
                            "probe accounting")
                for side in ("planner", "source"):
                    modes = [o[side] for o in data]
                    field = side + "_skip"
                    require(set(modes) <= {"backward", "delta", "rebuild"} and
                            str(modes.count("backward")) == r[field] == trial[field], "mode mismatch")
                for k in ("kept", "generated", "build", "probe_generated", "probe_checks"):
                    require(sum(int(o[k]) for o in data) == int(r[k]), ("bad sum", k))
                require(sum(o["status"] == "verified" for o in data) == int(trial["positive"]),
                        "wrong labels")
                if f == "dormant":
                    require(data[1]["kept"] == data[1]["source_rules"] == "7", "boundary")
        print(f, n)
        for a in ARMS:
            items = rows[a]
            print(f"  {a:8} {mid(items, 'total'):8.3f} ms  cold {mid(items, 'cold'):.3f}"
                  f"  peak {memory[a]:.3f} MiB  skip {mid(items, 'planner_skip'):.0f}"
                  f"+{mid(items, 'source_skip'):.0f}  probes {mid(items, 'probe_generated'):.0f}"
                  f"+{mid(items, 'probe_checks'):.0f}")
        b, w = pair(rows["auto"], rows["backward"])
        d, v = pair(rows["auto"], rows["delta"])
        print(f"  auto/backward {b:.5f} ({w}/6)  auto/delta {d:.5f} ({v}/6)")
        if f == "dormant":
            gates[f] = b <= .50 and w >= 5
        elif f == "outgoing":
            gates[f] = b <= 1.10
        else:
            gates[f"{f}-{n}"] = max(b, d) <= 1.10
    require(not any((prior, times, peaks, details, cases)), "extra rows")
    print(gates)
    return gates


if __name__ == "__main__":
    if not sys.argv[1:]:
        raise SystemExit("provide result directories")
    runs = [analyze(Path(p)) for p in sys.argv[1:]]
    if len(runs) == 2:
        print("both runs", {k: all(r[k] for r in runs) for k in runs[0]})
