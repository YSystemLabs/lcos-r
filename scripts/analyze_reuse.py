#!/usr/bin/env python3
"""Read-only paired analysis. Timing failures are reported separately from invalid trials."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.analyze_early import keyed, read
from scripts.analyze_incremental import mid, pair
from scripts.analyze_reach import outcome
from scripts.analyze_reach_switch import check_counts
from scripts.analyze_trigger import check_clock
from scripts.run_reuse import COUNTERS
from src.experiment.p2_audit import require
from src.experiment.reuse_cases import ARMS, DESIGNS, SEEDS, blocks, workload


def audits(folder):
    gs = keyed(read(folder, "graphs"), ["group"])
    for name in ("single", "moving", "cold_single", "cold_moving", "attachments"):
        row = gs.pop((name,))
        check_counts(row, 256 if name == "attachments" else 4096)
        if name.startswith("cold_"):
            require(min(int(row["omitted"]), int(row["source_omitted"])) > 0, "unused leaf path")
    require(not gs, "extra graphs")
    resume, = read(folder, "resume")
    check_counts(resume, 256)
    require(min(int(resume["planner"]), int(resume["source"])) > 0, "unused reverse continuation")
    faults = keyed(read(folder, "faults"), ["veto"])
    for cause, status, proof, length, route in (
        ("verification_limit", "verification_limit", "projected_goal", "0", "snapshot"),
        ("false_negative", "verified", "witness_repaired", "2", "gap"),
        ("nonminimal", "verified", "minimum_repaired", "2", "gap"),
    ):
        r = faults.pop((cause,))
        require((r["status"], r["proof"], r["corrected"], r["next_route"]) == (status, proof, length, route)
                and 0 < int(r["checks"]) <= 200_000, "fault recovery")
    require(not faults, "extra faults")


def items_check(items, row, frames):
    require(abs(float(items[0]["total"]) - float(row["cold"])) < .00002 and
            abs(sum(float(x["total"]) for x in items[1:]) - 12 * float(row["warm"])) < .00013,
            "combined request clocks")
    for f, item in zip(frames, items, strict=True):
        outcome(f, item)
        require(item["proof"] == ("support_proved" if f.length is None else "minimum_proved"), "proof")
    for k in COUNTERS:
        require(sum(int(x[k]) for x in items) == int(row[k]), ("sum", k))
    for name, prefix, bound, width in (("planner", "", "max_forward", 16),
                                       ("source", "source_", "max_source", 32)):
        require(sum(x[name] == "bypass" for x in items) == int(row[prefix + "stops"]), "stops")
        require(max(int(x[prefix + "forward_checks"]) for x in items) == int(row[bound]), "cap")
        for x in items:
            require(0 <= int(x[prefix + "group_checks"]) <= int(x[prefix + "forward_checks"]), "checks")
            require(int(x[prefix + "resumed"]) == (width if x[name] == "bypass" else 0), "prefix")
    require((items[0]["kept"], items[0]["proof_rules"]) == (row["first_kept"], row["first_rules"]),
            "first request")


def assess(family, rows):
    def compare(left, right):
        t, wins = pair(rows[left], rows[right])
        w, warm_wins = pair(rows[left], rows[right], "warm")
        print(f"  {left}/{right} total {t:.5f} ({wins}/8) warm {w:.5f} ({warm_wins}/8)")
        return t, wins, w, warm_wins

    verdict = {}
    t, wins, warm, _ = compare("combined", "terminal")
    v, n, _, _ = compare("combined", "auto")
    if family in ("fan_in", "wider"):
        for arm in ("group", "combined"):
            x, count = compare("group", "terminal")[:2] if arm == "group" else (t, wins)
            verdict[family + "_" + arm] = x <= .50 and count >= 7 and all(
                r["first_kept"] == r["first_rules"] == "7" and r["stops"] == r["source_stops"] == "0"
                for r in rows[arm])
        verdict[family + "_auto"] = v <= .95 and n >= 6
        compare("reuse", "group")
    elif family == "scatter":
        x, i, y, j = compare("reuse", "group")
        verdict["scatter"] = x <= .50 and y <= .20 and min(i, j) >= 7 and all(
            max(int(r["stops"]), int(r["source_stops"])) <= 2 for r in rows["reuse"])
        compare("reuse", "auto")
        print("  cold reuse/auto", pair(rows["reuse"], rows["auto"], "cold"))
    elif family not in ("deep", "flip"):
        verdict[family + "_guard"] = max(t, warm) <= 1.15
    if family == "pins17":
        x, i, y, j = compare("resume", "terminal")
        verdict["resume_time"] = max(x, y) <= .95 and min(i, j) >= 6
        verdict["resume_counts"] = all(
            int(a["generated"]) - int(b["generated"]) == int(b["resumed"]) == 13 * 16 and
            int(a["build_checks"]) - int(b["build_checks"]) == int(b["source_resumed"]) == 13 * 32 and
            a["kept"] == b["kept"] and a["proof_rules"] == b["proof_rules"]
            for a, b in zip(rows["terminal"], rows["resume"], strict=True))
    if family == "pins16":
        verdict["direct"] = all(r["resumed"] == r["source_resumed"] == r["forward_checks"] ==
                                r["source_forward_checks"] == "0" for arm in ARMS for r in rows[arm])
    return verdict


def analyze(folder):
    print(folder, read(folder, "environment"))
    audits(folder)
    peaks = keyed(read(folder, "peaks"), ["family", "size", "seed", "arm"])
    verdict = {}
    for family, n in DESIGNS:
        times = keyed(read(folder, "times_" + family), ["family", "size", "seed", "arm"])
        detail = keyed(read(folder, "steps_" + family), ["seed", "step"])
        rows, memory = {a: [] for a in ARMS}, {}
        _, frames = workload(family, n, SEEDS[0])
        for seed, order in blocks():
            for slot, arm in enumerate(order):
                key = family, str(n), str(seed), arm
                r = times.pop(key)
                require(int(r["slot"]) == slot and int(r["known"]) == 13 and
                        int(r["positive"]) == sum(f.length is not None for f in frames), "coverage")
                check_clock(r)
                rows[arm].append(r)
                if seed == SEEDS[0]:
                    memory[arm] = int(peaks.pop(key)["peak_bytes"]) / 2**20
                require(max(int(r["max_forward"]), int(r["max_source"])) <=
                        (40_000 if arm == "auto" else 64), "budget")
                if arm == "combined":
                    items_check([detail.pop((str(seed), str(i))) for i in range(13)], r, frames)
        require(not times and not detail, "extra measurements")
        print(family)
        for arm, data in rows.items():
            print(f"  {arm:9} {mid(data, 'total'):8.3f} cold {mid(data, 'cold'):7.3f}"
                  f" warm {mid(data, 'warm'):7.4f} stops {mid(data, 'stops'):.0f}+"
                  f"{mid(data, 'source_stops'):.0f} MiB {memory[arm]:.3f}")
        verdict.update(assess(family, rows))
    require(not peaks, "extra peak measurements")
    print(verdict)
    return verdict


if __name__ == "__main__":
    results = [analyze(Path(p)) for p in sys.argv[1:]]
    require(len(results) == 2, "pass both result directories")
    print("both", {k: all(r[k] for r in results) for k in results[0]})
