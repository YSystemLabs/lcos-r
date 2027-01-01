#!/usr/bin/env python3
"""Read-only paired analysis. Refuse missing, duplicate or unmatched blocks."""
import csv
from collections import Counter
from pathlib import Path
from statistics import median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.experiment.early_cases import BLOCKS, JOBS, SIZES, workload
from src.experiment.p2_audit import require


def read(folder, name):
    with (folder / f"{name}.csv").open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def keyed(rows, keys):
    grouped = {tuple(r[k] for k in keys): r for r in rows}
    require(len(grouped) == len(rows), ("duplicate", keys))
    return grouped


def ratio(a, b):
    if not a or not b or any(r["known"] != r["jobs"] for r in a + b):
        return None
    pairs = [float(x["total"]) / float(y["total"]) for x, y in zip(a, b, strict=True)]
    return median(pairs), sum(v < 1 for v in pairs)


def describe(a, b):
    data = ratio(a, b)
    return "n/a" if data is None else f"{data[0]:.4f} ({data[1]}/{len(a)})"


def analyze(folder):
    print(folder, read(folder, "environment"))
    require(sum(int(r["cases"]) for r in read(folder, "regression")) == 415, "regression")
    graph_counts = Counter()
    for r in read(folder, "graphs"):
        graph_counts[r["group"]] += int(r["cases"])
    require(graph_counts == {"attachments": 256, "directed": 4096}, "graph audit")
    keys = ["family", "size", "seed"]
    trials = keyed(read(folder, "trials"), keys + ["job"])
    times = keyed(read(folder, "times"), keys + ["arm"])
    peaks = keyed(read(folder, "peaks"), keys + ["arm"])
    results = {}
    for family, jobs in JOBS.items():
        details = keyed(read(folder, family), keys + ["arm", "job"])
        for size in SIZES:
            samples = {a: [] for a in ("legacy", "product", "join", "early")}
            memory = {}
            for block, (seed, order) in enumerate(BLOCKS):
                key = (family, str(size), str(seed))
                if size < 1000:
                    order = order + ("legacy",) if block % 2 else ("legacy",) + order
                _, tasks = workload(family, size, seed)
                checked = {j: trials.pop(key + (j,)) for j in jobs}
                if family == "signal":
                    incoming = trials.pop(key + ("incoming",))
                    require((int(incoming["objects"]), int(incoming["kept"]), incoming["steps"]) ==
                            (size, size - 1, "7"), "missing counterexample")
                for slot, arm in enumerate(order):
                    arm_key = key + (arm,)
                    r = times.pop(arm_key)
                    require(int(r["slot"]) == slot and int(r["jobs"]) == len(jobs) and
                            float(r["recovery"]) == 0 and float(r["total"]) > 0, "batch")
                    rows = [details.pop(arm_key + (job,)) for job in jobs]
                    known = 0
                    for job, t, obs in zip(jobs, tasks, rows, strict=True):
                        if obs["status"] not in ("verified", "unsolvable"):
                            require(arm in ("legacy", "product") and obs["status"] in
                                    ("binding_limit", "instance_limit", "depth_limit",
                                     "timeout", "verification_limit"), "unexpected unknown")
                            continue
                        known += 1
                        require((obs["status"], int(obs["steps"])) ==
                                (t["expected_status"], t.get("expected_length", 0)), "outcome")
                        if arm == "early":
                            require(all(checked[job][k] == obs[k] for k in
                                        ("status", "generated", "objects", "kept", "bindings")),
                                    "audit discrepancy")
                            if job.startswith("fixed"):
                                k = 7 if family == "signal" else 9
                                require((int(obs["generated"]), int(obs["kept"]), int(obs["objects"])) ==
                                        (k, k, 8), "scope growth")
                    require(known == int(r["known"]), "coverage")
                    for phase in ("prepare", "select", "bfs", "verify"):
                        require(abs(sum(float(o[phase]) for o in rows) - float(r[phase])) < 0.001,
                                "phase mismatch")
                    samples[arm].append(r)
                    if not block:
                        p = peaks.pop(arm_key)
                        require(p["known"] == r["known"] and p["jobs"] == r["jobs"], "peak coverage")
                        memory[arm] = int(p["peak_bytes"]) / 2**20
            legacy, product, join, early = samples.values()
            value, wins = ratio(early, join)
            if size == 1000:
                results[family] = value <= 0.90 and wins >= 5
            print(f"{family} {size}  product/legacy {describe(product, legacy)}  "
                  f"join/product {describe(join, product)}  early/join {describe(early, join)}")
            for arm, data in samples.items():
                if not data:
                    continue
                known = sum(int(r["known"]) for r in data)
                print(f"  {arm:8} {known}/{len(jobs)*len(data)}  "
                      f"{median(float(r['total']) for r in data):.3f} ms  {memory[arm]:.3f} MiB")
        require(not details, "unexpected detail records")
    require(not trials and not times and not peaks, "unexpected records")
    print("1,000-object gate", results)
    return results


if __name__ == "__main__":
    if not sys.argv[1:]:
        raise SystemExit("provide result directories")
    runs = [analyze(Path(x)) for x in sys.argv[1:]]
    if len(runs) == 2:
        print("both runs", {f: all(r[f] for r in runs) for f in JOBS})
