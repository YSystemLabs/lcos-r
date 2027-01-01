#!/usr/bin/env python3
"""Validate P2's paired observations and calculate frozen decisions from CSV."""
import argparse
from collections import Counter
import csv
from itertools import product
import json
from pathlib import Path
from statistics import median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.experiment.p15 import source_model
from src.experiment.p15_cases import heldout
from src.experiment.p2 import OUT
from src.experiment.p2_audit import require
from src.experiment.p2_cases import ARMS, BLOCKS, SIZES, FAMILIES, worlds

BLOCK = range(BLOCKS)
METRICS = ("total_ms", "setup_ms", "pos_ms", "neg_ms", "verify_ms", "build_ms", "check_ms",
           "fallback_ms", "dfs_checks", "build_checks", "proof_checks", "proof_states", "fallbacks")


def read(directory, name, keys):
    with (directory / (name + ".csv")).open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    d = {tuple(r[c] for c in keys.split()): r for r in rows}
    require(len(rows) == len(d) > 0, f"duplicate or missing {name}")
    return d


def totals(rows, arm, key):
    return [sum(float(r[key]) for r in rows if r["arm"] == arm and int(r["block"]) == b)
            for b in BLOCK]


def ratios(a, b):
    require(len(a) == len(b) == BLOCKS and min(*a, *b) > 0, "bad paired costs")
    return [l / r for l, r in zip(a, b)]


def paired(rows, details=False):
    result = {}
    for arm in ARMS:
        keys = METRICS if details else ("total_ms", "neg_ms", "dfs_checks", "build_checks", "proof_checks")
        m = {key: median(totals(rows, arm, key)) for key in keys}
        if arm != "full":
            r = ratios(totals(rows, arm, "total_ms"), totals(rows, "full", "total_ms"))
            m.update(ratio=median(r), wins=sum(v < 1 for v in r))
            if details:
                m["block_ratios"] = r
        result[arm] = m
    return result


def timing(directory, name):
    d = read(directory, name, "block family n arm")
    require(len(d) == BLOCKS * len(FAMILIES) * len(SIZES) * len(ARMS), name)
    for f, n in product(FAMILIES, map(str, SIZES)):
        for arm in ARMS:
            rows = [d[str(b), f, n, arm] for b in BLOCK]
            require(Counter(r["slot"] for r in rows) == {"0": 2, "1": 2, "2": 2}, "order")
        for b in BLOCK:
            rows = [d[str(b), f, n, a] for a in ARMS]
            require(len({r["slot"] for r in rows}) == 3 and
                    len({(r["first"], r["bindings"]) for r in rows}) == 1, "unmatched")
            for r in rows:
                require(r["positive"] == r["negative"] == "2", "unmatched coverage")
                require(abs(float(r["total_ms"]) - sum(float(r[k]) for k in
                            ("setup_ms", "neg_ms", "pos_ms"))) < .00003, "inconsistent wall time")
                if r["arm"] == "full":
                    require(int(r["dfs_checks"]) > 0 and r["certified"] == r["fallbacks"] == "0", "base")
                else:
                    require(int(r["certified"]) + int(r["fallbacks"]) == 2, "missing proof status")
                    if r["arm"] == "damaged":
                        require(r["reasons"].startswith("missing_start") and
                                int(r["dfs_checks"]) > 0, "did not recover")
    rows = list(d.values())
    return dict(all=paired(rows, True),
                sizes={n: paired([r for r in rows if int(r["n"]) == n]) for n in SIZES},
                families={f: paired([r for r in rows if r["family"] == f]) for f in FAMILIES})


def audit(directory):
    reg = read(directory, "regression", "group name")
    result = {}
    for group, tasks in (("switch", list(worlds())), ("old", source_model()[1]),
                         ("heldout", list(heldout()))):
        counts = Counter()
        for t in tasks:
            r = reg[group, t["name"]]
            require(r["status"] == t["expected_status"] and
                    r["steps"] == str(t.get("expected_length", "")), "incorrect result")
            counts[r["status"]] += 1
            counts["certified"] += r["proof"] == "certified"
        result[group] = dict(counts)
    require(len(reg) == 415, "missing regression")
    faults = read(directory, "faults", "fault task")
    bridges = {(f + "_" + str(i)) for f in FAMILIES for i in (0, 1)}
    require({task for (fault, task) in faults if fault == "bridge"} == bridges, "bridge list")
    expected = {"version", "object", "type", "initial", "goal", "omit_goal_fact", "omit_action",
                "drop_guard", "delete_negative", "tamper_effect", "missing_initial",
                "missing_successor", "goal_present"}
    require({f for f, _ in faults if f != "bridge"} == expected and len(faults) == 21, "fault list")
    for (fault, _), r in faults.items():
        require(r["rejected"] not in ("", "certified") and
                (r["first"] == "false_negative" and r["final"] == "verified" if fault == "bridge"
                 else r["first"] == r["rejected"] and r["final"] == "unsolvable"), "fault accepted")
    result.update(mutations=len(expected), bridges=len(bridges))
    return result


def stress(directory):
    rows = read(directory, "stress", "family n task arm")
    require(len(rows) == 26, "stress rows")
    groups = {}
    for label, subset in (("new", [(f, "14", f + "_" + str(i)) for f in FAMILIES for i in (0, 1)]),
                          ("side", [("side", str(n), "side_device") for n in (0, 4, 8, 10, 12)])):
        counts, checks = Counter(), []
        for key in subset:
            for a in ("full", "local"):
                r = rows[key + (a,)]
                require(r["status"] in ("unsolvable", "verification_limit"), "stress outcome")
                counts[a + "_" + r["status"]] += 1
                cost = sum(int(r[k]) for k in ("build", "checks", "dfs"))
                require(0 < cost <= 200000, "stress budget")
                if a == "local":
                    checks.append(cost)
        groups[label] = dict(counts, min_local=min(checks), max_local=max(checks))
    return groups


def control(directory):
    d = read(directory, "prebound", "block linked n family")
    require(len(d) == BLOCKS * 2 * len(SIZES) * len(FAMILIES), "control rows")
    result = {}
    for k, name in enumerate(("independent", "linked")):
        metrics = {}
        for n in (None, *SIZES):
            subset = SIZES if n is None else (n,)
            def times(key):
                return [sum(float(d[str(b), str(k), str(i), f][key + "_ms"])
                            for i, f in product(subset, FAMILIES)) for b in BLOCK]
            v = ratios(times("local"), times("bound"))
            metrics["all" if n is None else str(n)] = dict(ratio=median(v), wins=sum(x < 1 for x in v))
        result[name] = metrics
    return result


def prior(directory):
    rows = read(directory, "prior", "split block arm")
    require(len(rows) == 24, "missing prior pairs")
    result = {}
    for name, pos, neg in (("old", 56, 15), ("heldout", 28, 4)):
        for b in BLOCK:
            a, c = (rows[name, str(b), k] for k in ("full", "local"))
            require(a["slot"] != c["slot"] and a["bindings"] == c["bindings"] and
                    all((int(r["positive"]), int(r["negative"])) == (pos, neg)
                        for r in (a, c)), "prior workload")
        subset = [r for r in rows.values() if r["split"] == name]
        result[name] = {}
        for k in ("total_ms", "neg_ms"):
            v = ratios(totals(subset, "local", k), totals(subset, "full", k))
            result[name][k] = dict(ratio=median(v), wins=sum(x < 1 for x in v))
    return result


def analyze(directory):
    result = dict(audit=audit(directory), stress=stress(directory))
    mem = read(directory, "memory", "linked n family arm")
    require(len(mem) == 72, "memory")
    for i, name in enumerate(("independent", "linked")):
        data = timing(directory, name)
        data["max_runtime_bytes"] = {a: max(int(mem[str(i), str(n), f, a]["runtime_bytes"])
                                            for n, f in product(SIZES, FAMILIES)) for a in ARMS}
        result[name] = data
    a, b = result["independent"], result["linked"]
    useful = a["all"]["local"]["ratio"] <= .80 and a["all"]["local"]["wins"] >= 5
    result["gates"] = dict(independent=useful,
                           general=useful and b["all"]["local"]["ratio"] <= 1.1 and
                           a["sizes"][0]["local"]["ratio"] <= 1.1)
    if (directory / "prebound.csv").exists():
        result["diagnostic"] = control(directory)
    if (directory / "prior.csv").exists():
        result["prior"] = prior(directory)
    if (directory / "full_recheck.csv").exists():
        large = read(directory, "full_recheck", "task")
        require(set(large) == {(f"{f}_{i}",) for f in FAMILIES for i in (0, 1)} |
                {("side_device",)} and all(r["status"] == "unreachable" and
                200000 < int(r["full_checks"]) <= int(r["budget"]) for r in large.values()),
                "large budget confirmation")
        result["raised_confirmed"] = len(large)
    return result


def compact(x):
    if isinstance(x, dict):
        return {k: compact(v) for k, v in x.items()}
    if isinstance(x, list):
        return [compact(v) for v in x]
    return round(x, 8) if isinstance(x, float) else x


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    folder = parser.parse_args().out
    result = compact(analyze(folder))
    (folder / "summary.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(result["gates"], result.get("diagnostic"))
    for name in ("independent", "linked"):
        for arm in ARMS:
            print(name, arm, result[name]["all"][arm])
        print(result[name]["max_runtime_bytes"])
