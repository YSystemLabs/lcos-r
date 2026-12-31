#!/usr/bin/env python3
"""Recompute the decision from the tracked P1 CSVs. No third-party dependencies."""
import argparse
import csv
import json
from pathlib import Path
from statistics import median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.experiment.p1 import ARMS, DEFAULT, DELTAS, ORDERS, ROTATIONS, _order, inputs
from src.experiment.p1_cases import SIZES, active, stress


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def read(folder, name, fields):
    with (folder / (name + ".csv")).open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    keys = [tuple(row[k] for k in fields) for row in rows]
    require(len(keys) == len(set(keys)), f"duplicate {name} rows")
    return dict(zip(keys, rows))


def rounded(x):
    return round(x, 4)


def analyze(folder):
    arms, blocks = ARMS, tuple(map(str, range(len(ARMS))))
    counts = read(folder, "correctness", ("order", "arm"))
    require(len(counts) == len(ORDERS) * len(arms), "order count")
    tasks = inputs()[2]
    for order in ORDERS:
        cases = [t for i in range(5) for t in active(tasks, order, i)]
        positive = sum(t["expected_status"] == "verified" for t in cases)
        for arm in arms:
            row = counts[_order(order), arm]
            observed = [int(row[k]) for k in ("cases", "verified", "unsolvable", "old_rechecks",
                                               "rollbacks")]
            require(observed == [len(cases), positive, len(cases) - positive,
                                 len(cases) - len(tasks), 0], f"failed checks: {order} {arm}")
    metrics = ("cases", "verified", "unsolvable", "old_rechecks", "rollbacks", "bindings",
               "expanded", "generated", "loaded", "kept", "active_objects")
    report = {"checks": {arm: {k: sum(int(counts[_order(o), arm][k]) for o in ORDERS)
                               for k in metrics} for arm in arms}}
    final = read(folder, "s4", ("name",))
    require(len(final) == len(tasks), "final stage task count")
    for t in tasks:
        r = final[(t["name"],)]
        require(r["split"] == t["split"] and r["status"] == t["expected_status"]
                and r["steps"] == str(t.get("expected_length", "")), "S4 label drift")
        for a, b in (("demand", "global"), ("slice", "full")):
            require(all(r[a + "_" + k] == r[b + "_" + k]
                        for k in ("bindings", "expanded", "generated", "kept")),
                    "global compilation changed search workload")
    report["s4"] = {}
    for split in ("p0", "new"):
        group = [r for r in final.values() if r["split"] == split]
        report["s4"][split] = dict(cases=len(group),
                                   verified=sum(r["status"] == "verified" for r in group),
                                   bindings={a: sum(int(r[a + "_bindings"]) for r in group)
                                             for a in arms})
    timings = read(folder, "timings", ("regime", "order", "block", "arm"))
    require(len(timings) == 125, "timing count")
    for regime, orders in (("growth", ROTATIONS), ("reuse", (DELTAS,))):
        pairs = [(_order(o), b) for o in orders for b in blocks]
        def sample(key, arm):
            return timings[(regime, *key, arm)]

        for order, block in pairs:
            require({sample((order, block), a)["slot"] for a in arms} == set(blocks),
                    "unbalanced timing")
            for arm in arms:
                s = sample((order, block), arm)
                require(float(s["total_ms"]) > 0 and int(s["rollbacks"]) == 0, "invalid trial")
                if regime == "growth":
                    require(all(s[k] == counts[order, arm][k] for k in metrics), "count drift")
                else:
                    require([int(s[k]) for k in ("cases", "verified", "unsolvable")]
                            == [710, 560, 150], "reuse drift")
        for o in orders:
            for arm in arms:
                require({sample((_order(o), b), arm)["slot"] for b in blocks} == set(blocks),
                        "imbalanced arm")
        phases = ("total_ms", "setup_ms", "prepare_ms", "select_ms", "bfs_ms", "verify_ms")
        totals = {a: {metric: rounded(median(float(sample(key, a)[metric]) for key in pairs))
                      for metric in phases} for a in arms}

        def paired(a, b, keys):
            return median(float(sample(k, a)["total_ms"]) / float(sample(k, b)["total_ms"])
                          for k in keys)

        effects = {f"{a}/{b}": rounded(paired(a, b, pairs)) for a, b in [
            ("full", "demand"), ("global", "demand"), ("slice", "demand"),
            ("full", "slice"), ("demand", "mapping"), ("full", "mapping")]}
        order_ratios = {_order(o): paired("full", "demand", [(_order(o), b) for b in blocks])
                        for o in orders}
        report[regime] = dict(medians=totals, paired_total_ratios=effects,
                              full_over_demand_by_order={o: rounded(x) for o, x in order_ratios.items()})
        report[regime]["full_faster_pairs"] = sum(paired("full", "demand", [k]) < 1
                                                  for k in pairs)
        report[regime]["pairs"] = len(pairs)
        if regime == "growth":
            report["meets_default_gate"] = (paired("full", "demand", pairs) <= .90
                                             and max(order_ratios.values()) < 1)

    memory = read(folder, "memory", ("order", "arm"))
    require(len(memory) == 20, "memory count")
    report["median_python_peak_KiB"] = {
        arm: rounded(median(int(memory[_order(o), arm]["peak_bytes"]) for o in ROTATIONS) / 1024)
        for arm in arms}
    retries = read(folder, "recovery", ("arm", "task"))
    require(len(retries) == 10, "recovery count")
    labels = {t["name"]: t["expected_status"] for t in tasks}
    for (arm, name), row in retries.items():
        require(arm in ("slice", "full") and row["failure"] == "invalid_slice"
                and row["final_status"] == labels[name], "failed fault injection")
    report["injections"] = dict(recovered=len(retries), median_recovery_ms=rounded(
        median(float(row["recovery_ms"]) for row in retries.values())))

    pressure = read(folder, "stress", ("family", "n", "arm", "block"))
    require(len(pressure) == 3 * len(SIZES) * len(arms) * len(blocks), "stress count")
    report["stress"] = {}
    for task in stress():
        family, n = task["family"], str(task["n"])
        row = report["stress"].setdefault(family, {}).setdefault(n, {})
        for arm in arms:
            trials = [pressure[family, n, arm, b] for b in blocks]
            require(len({(r["status"], r["bindings"], r["kept"]) for r in trials}) == 1,
                    f"non-deterministic pressure result {family} {n} {arm}")
            r = trials[0]
            cell = dict(status=r["status"], bindings=int(r["bindings"]), retained=int(r["kept"]))
            if r["status"] == "verified":
                require(all(int(x["steps"]) == task["expected_length"] for x in trials), "cost drift")
                cell["median_ms"] = rounded(median(float(x["total_ms"]) for x in trials))
            else:
                require(r["status"] in {"depth_limit", "timeout", "instance_limit", "binding_limit",
                                        "verification_limit"}, "unexpected pressure failure")
            row[arm] = cell
    report["stress_coverage"] = {
        arm: sum(r[arm]["status"] == "verified" for family in report["stress"].values()
                 for r in family.values()) for arm in arms}
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT)
    dest = parser.parse_args().out
    summary = analyze(dest)
    (dest / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "stress"}, indent=2))
