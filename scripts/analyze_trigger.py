#!/usr/bin/env python3
"""Recompute every declared decision from paired runs and independent audit records."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.analyze_early import keyed, read
from scripts.analyze_incremental import mid, pair
from scripts.analyze_reach import outcome
from scripts.analyze_reach_switch import check_counts
from src.experiment.p2_audit import require
from src.experiment.trigger_cases import ARMS, DESIGNS, GRID, SEEDS, blocks, workload


def check_clock(row):
    # The batch clock never stops. The individual clocks exclude the loop
    # between requests, which can be preempted. Keep this cost in total.
    total, first, warm = (float(row[k]) for k in ("total", "cold", "warm"))
    gap = total - first - 12 * warm
    require(first > 0 and warm > 0 and -.00008 <= gap < total, "inconsistent clock")
    if gap >= .1:
        print("inter-request gap (ms)", row["family"], row["arm"], row["seed"], round(gap, 5))


def checks(folder):
    groups = dict(old=71, heldout=32, switch=312, attachments=256, directed=4096, guarded=6)
    for name in ("prior", "full"):
        rows = keyed(read(folder, name), ["group"])
        if name == "full":
            groups.update(pulse_small=13, gated_small=13)
        for key, n in groups.items():
            check_counts(rows.pop((key,)), n)
        require(not rows, "surplus regression rows")
    faults = keyed(read(folder, "faults"), ["veto"])
    require(set(faults) == {("false_negative",), ("nonminimal",)} and
            all(x["corrected"] == "2" and x["next_route"] == "snapshot" for x in faults.values()),
            "fault recovery")
    sweep = keyed(read(folder, "grid"), ["case"])
    for i, design in enumerate(GRID):
        item = sweep.pop((str(i),))
        require(tuple(int(item[x]) for x in ("seeds", "active", "degree")) == design, "grid")
        require(int(item["starts"]) == int(item["source_starts"]) == 1 + design[1], "grid seeds")
        require(int(item["reviewed"]) == int(item["source_reviewed"]) == 1 + design[0], "grid coverage")
        require(max(int(item["forward"]), int(item["source_forward"])) <= 64, "grid cap")
    require(not sweep, "surplus grid rows")


def verify_steps(items, summary, audit, frames):
    for r, frame in zip(items, frames, strict=True):
        outcome(frame, r)
        require(r["proof_status"] == ("support_proved" if frame.length is None else "minimum_proved"),
                "incomplete proof")
        require(max(int(r["forward"]), int(r["source_forward"])) <= 64, "forward cap")
        for k, field in (("planner", "forward"), ("source", "source_forward")):
            require(r[k] in ("backward", "delta", "rebuild", "bypass"), "bad route")
            if r[k] == "bypass":
                require(r[field] == "64", "early cutoff")
    for k in ("kept", "rules", "starts", "source_starts"):
        require(sum(int(r[k]) for r in items) == int(audit[k]), ("oracle counts", k))
    for k in ("kept", "forward", "source_forward", "trigger_reviewed", "source_trigger_reviewed",
              "trigger_rows", "source_trigger_rows", "trigger_overflow", "source_trigger_overflow"):
        require(sum(int(r[k]) for r in items) == int(summary[k]), ("counter mismatch", k))
    for k in ("trigger_reviewed", "source_trigger_reviewed"):
        require(max(int(r[k]) for r in items[1:]) == int(summary["max_warm_" + k])
                and items[0][k] == summary["cold_" + k], "reviewed counts")
    for k, field in (("planner", "stops"), ("source", "source_stops")):
        require(sum(r[k] == "bypass" for r in items) == int(summary[field]), "fallback count")
    require(items[1]["kept"] == summary["edit_kept"] and items[1]["rules"] == summary["edit_rules"],
            "first edit counts")
    require(abs(float(items[0]["total"]) - float(summary["cold"])) < .00002 and
            abs(sum(float(r["total"]) for r in items[1:]) - 12 * float(summary["warm"])) < .00013,
            "individual request clocks")


def analyze(folder):
    print(folder, read(folder, "environment"))
    checks(folder)
    keys = ["family", "size", "seed"]
    audits = keyed(read(folder, "trials"), keys)
    peaks = keyed(read(folder, "peaks"), keys + ["arm"])
    decisions = {}
    for family, n in DESIGNS:
        times = keyed(read(folder, "times_" + family), keys + ["arm"])
        steps = keyed(read(folder, "steps_" + family), keys + ["step"])
        rows, memory = {arm: [] for arm in ARMS}, {}
        _, frames = workload(family, n, SEEDS[0])
        for seed, order in blocks():
            key = family, str(n), str(seed)
            audit = audits.pop(key)
            check_counts(audit, 13)
            require(sum(frame.length is not None for frame in frames) == int(audit["positive"]), "labels")
            for slot, arm in enumerate(order):
                ak = key + (arm,)
                r = times.pop(ak)
                require(int(r["slot"]) == slot and r["known"] == "13" and r["positive"] == audit["positive"],
                        "arm order or coverage")
                check_clock(r)
                if arm in ("trigger", "rescan", "bounded"):
                    require(max(int(r["max_forward"]), int(r["max_source"])) <= 64, "propagation limit")
                rows[arm].append(r)
                if seed == SEEDS[0]:
                    memory[arm] = int(peaks.pop(ak)["peak_bytes"]) / 2**20
                if arm == "trigger":
                    verify_steps([steps.pop(key + (str(i),)) for i in range(13)], r, audit, frames)
                    if family == "many":
                        require(r["edit_kept"] == r["edit_rules"] == "7"
                                and r["stops"] == r["source_stops"] == "0", "lost boundary")
            for k in ("kept", "proof", "stops", "source_stops", "edit_kept", "edit_rules"):
                require(rows["trigger"][-1][k] == rows["rescan"][-1][k], ("rescan", k))
        require(not times and not steps, "surplus timing data")
        print(family, n)
        for arm in ARMS:
            values = rows[arm]
            print(f"  {arm:8s} total {mid(values,'total'):8.3f} cold {mid(values,'cold'):7.3f}"
                  f" warm {mid(values,'warm'):7.4f} peak {memory[arm]:6.3f}"
                  f" index {mid(values,'trigger_ms'):.4f}+{mid(values,'source_trigger_ms'):.4f}"
                  f" reviewed {mid(values,'trigger_reviewed'):.0f}+{mid(values,'source_trigger_reviewed'):.0f}")
        current = rows["trigger"]
        pairs = {}
        for ref in ARMS[:-1]:
            (t, w), (v, z) = pairs[ref] = (pair(current, rows[ref]), pair(current, rows[ref], "warm"))
            print(f"  vs {ref:8s} {t:.5f} ({w}/10)  warm {v:.5f} ({z}/10)")
        (b, faster), (h, _) = pairs["bounded"]
        if family == "many":
            decisions["many_bounded"] = b <= .50 and faster >= 8
            decisions["many_auto"] = pairs["auto"][0][0] <= 1.15
        elif family in ("pulse", "isolated"):
            (t, w), (v, z) = pairs["rescan"]
            decisions[family + "_local"] = max(int(r[k]) for r in current for k in
                ("max_warm_trigger_reviewed", "max_warm_source_trigger_reviewed")) <= 2
            decisions[family + "_warm"] = v <= .80 and z >= 8
            decisions[family + "_total"] = t <= .90 and w >= 8
        elif family != "gated":
            decisions[family + "_total"] = b <= 1.15
            decisions[family + "_warm"] = h <= 1.15
    require(not peaks and not audits, "surplus audit or memory rows")
    print(decisions)
    return decisions


if __name__ == "__main__":
    if not sys.argv[1:]:
        raise SystemExit("provide result directories")
    runs = [analyze(Path(p)) for p in sys.argv[1:]]
    if len(runs) == 2:
        print("both runs", {k: all(r[k] for r in runs) for k in runs[0]})
