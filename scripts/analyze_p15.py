#!/usr/bin/env python3
"""Validate recorded observations and apply the P1.5 rules using paired medians."""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path
from statistics import median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.experiment.p1 import _order, inputs
from src.experiment.p1_cases import ORDERS, active
from src.experiment.p15 import OUT, STRATEGIES as ARMS
from src.experiment.p15_cases import FAMILIES, GROWTH, heldout


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(folder, filename, columns, count):
    with (folder / (filename + ".csv")).open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    result = {tuple(r[c] for c in columns.split()): r for r in rows}
    require(len(result) == len(rows) == count, f"missing or duplicate {filename} records")
    return result


def compare(left, right, field):
    require(len(left) == len(right) and all(l["block"] == r["block"]
            for l, r in zip(left, right)), "unpaired costs")
    return median(float(l[field]) / float(r[field]) for l, r in zip(left, right))


def stats(rows):
    for key in ("bindings", "expanded", "generated", "kept", "sliced", "schemas"):
        require(len({r[key] for r in rows}) == 1, "non-deterministic search work")
    require(all(abs(float(r["requests_ms"]) + float(r["setup_ms"]) - float(r["total_ms"])) < .00003
                for r in rows), "inconsistent total cost")
    require(set(r["slot"] for r in rows) == set(map(str, range(len(ARMS)))), "slot imbalance")
    return {k: median(float(r[k]) for r in rows) for k in (
        "setup_ms", "requests_ms", "total_ms", "positive_ms", "negative_ms",
        "prepare_ms", "select_ms", "bfs_ms", "verify_ms", "sliced", "bindings", "schemas")}


def compact(value):
    if isinstance(value, dict):
        return {k: compact(v) for k, v in value.items()}
    return round(value, 5) if isinstance(value, float) else value


def analyze(folder):
    _, _, old = inputs()
    tasks = list(heldout())
    orders = read(folder, "orders", "order strategy", len(ORDERS) * len(ARMS))
    order_checks = 0
    for order in ORDERS:
        expected = Counter(t["expected_status"] for i in range(5) for t in active(old, order, i))
        for a in ARMS:
            row = orders[_order(order), a]
            require(all(int(row[k]) == expected[k] for k in ("verified", "unsolvable")),
                    "failed domain order")
            order_checks += sum(expected.values())
    result = {"order_checks": order_checks}
    cases = read(folder, "cases", "section name strategy", (len(old) + len(tasks)) * len(ARMS))
    paired = read(folder, "paired", "section strategy block", 75)
    gates = {}
    for section, workload, blocks in (("selection", tasks, 10), ("reuse", old, 5)):
        for t in workload:
            observations = []
            for a in ARMS:
                r = cases[section, t["name"], a]
                require(r["status"] == t["expected_status"] and
                        r["steps"] == str(t.get("expected_length", "")), "wrong answer")
                observations.append(tuple(r[k] for k in ("bindings", "expanded", "kept")))
            require(len(set(observations[:3])) == 1, "unsliced arms differ")
        series = {a: [paired[section, a, str(i)] for i in range(blocks)] for a in ARMS}
        for a in ARMS:
            work = sum(int(cases[section, t["name"], a]["bindings"]) for t in workload)
            pos = sum(t["expected_status"] == "verified" for t in workload)
            require(all(int(r["calls"]) == len(workload) and int(r["bindings"]) == work
                        and int(r["positives"]) == pos and int(r["negatives"]) == len(workload) - pos
                        for r in series[a]), "batch mismatch")
        medians = {a: stats(rows) for a, rows in series.items()}
        ratios = {}
        for a, b in (("auto", "indexed"), ("auto", "always"), ("snapshot", "p1"),
                     ("indexed", "snapshot")):
            ratios[f"{a}/{b}"] = {k: compare(series[a], series[b], k)
                                   for k in ("requests_ms", "total_ms")}
        result[section] = dict(medians=medians, ratios=ratios)
        if section == "selection":
            gates["auto_candidate"] = (ratios["auto/indexed"]["requests_ms"] <= .90
                                       and ratios["auto/always"]["requests_ms"] <= 1.05)
        else:
            gates["version_reuse"] = ratios["snapshot/p1"]["total_ms"] <= .80
    result["family_sum_of_case_medians_ms"] = {
        f: {a: sum(float(cases["selection", t["name"], a]["median_ms"])
                   for t in tasks if t["family"] == f) for a in ARMS} for f in FAMILIES}
    probes = read(folder, "probes", "linked", 2)
    require(all(int(probes[str(i),]["verified"]) == GROWTH[-1] for i in range(2)),
            "added actions not usable")
    growth = read(folder, "growth", "linked modules strategy block", 250)
    memory = read(folder, "memory", "linked modules strategy", 20)
    for link in ("0", "1"):
        condition = "independent" if link == "0" else "linked"
        costs = {}
        for a in ARMS:
            series = {n: [growth[link, str(n), a, str(i)] for i in range(5)] for n in GROWTH}
            for n, rows in series.items():
                require(all(int(r["actions"]) == 36 + n and int(r["calls"]) == 15
                            and int(r["positives"]) == 12 and int(r["negatives"]) == 3
                            for r in rows), "growth mismatch")
            per_scale = {n: stats(rows) for n, rows in series.items()}
            hi, lo = series[GROWTH[-1]], series[0]
            ratios = {k: compare(hi, lo, k) for k in ("positive_ms", "negative_ms",
                                                        "setup_ms", "total_ms")}
            peaks = {n: int(memory[link, str(n), a]["runtime_peak_bytes"]) for n in (0, GROWTH[-1])}
            costs[a] = dict(endpoint_ratios=ratios, runtime_peak_bytes=peaks,
                            series=per_scale if a == "indexed" else {n: per_scale[n] for n in peaks})
            if link == "0" and a == "indexed":
                stable = all(r["bindings"] == lo[0]["bindings"] for rows in series.values() for r in rows)
                gates["warm_positive"] = ratios["positive_ms"] <= 1.2 and stable
                gates["negative"] = ratios["negative_ms"] <= 1.2
                gates["whole_lifetime"] = all((gates["warm_positive"], gates["negative"],
                                                ratios["total_ms"] <= 1.2))
        result[condition] = costs
    result["gates"] = gates
    return compact(result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    directory = parser.parse_args().out
    report = analyze(directory)
    (directory / "summary.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(report["gates"])
    for regime in ("selection", "reuse"):
        print(regime, report[regime]["ratios"])
    for regime in ("independent", "linked"):
        print(regime, report[regime]["indexed"]["endpoint_ratios"])
