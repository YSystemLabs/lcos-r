"""Paired P1 benchmark. Timed runs do not trace allocations or retain plans."""
import csv
from copy import deepcopy
import gc
import json
from pathlib import Path
import platform
import sys
from time import perf_counter
import tracemalloc
from unittest.mock import patch

from src.experiment.p1_cases import DELTAS, ORDERS, ROTATIONS, active, corpus, stress
from src.experiment.systems import load_sigma_0, load_deltas
from src.rewrite.planner import ARMS, PlannerSession
from src.rewrite import pass3_object_pruning as relevance

ROOT = Path(__file__).resolve().parents[2]
DEFAULT = ROOT / "results" / "p1"
TRACE = ROOT / "results" / "v2" / "p1-trace.jsonl"
TIMES = ("prepare_ms", "select_ms", "bfs_ms", "verify_ms", "recovery_ms")
COUNTS = ("generated", "loaded", "kept", "active_objects")


def inputs():
    # Expectations are read only by the harness, never by the query engine.
    p0 = json.loads((ROOT / "results" / "p0-regression.json").read_text(encoding="utf-8"))
    known = {x["name"]: x for group in p0.values() for x in group["shared_s4_cases"]}
    tasks = corpus()
    if {t["name"] for t in tasks if t["split"] == "p0"} != known.keys():
        raise AssertionError("P0 corpus drift")
    for task in tasks:
        if task["split"] == "p0":
            label = known[task["name"]]
            if label["status"] != task["expected_status"]:
                raise AssertionError(task["name"])
            if label["plan_length"] is not None:
                task["expected_length"] = label["plan_length"]
    return load_sigma_0(), dict(zip(DELTAS, load_deltas())), tasks


def check(task, obs, *, allow_limits=False, recovery=False):
    r = obs.result
    if obs.primary_failure and not recovery:
        raise AssertionError((task["name"], "unexpected rollback", obs))
    if allow_limits and r.status in ("binding_limit", "instance_limit", "depth_limit",
                                    "timeout", "verification_limit"):
        return
    if r.status not in ("verified", "unsolvable") or r.status != task["expected_status"]:
        raise AssertionError((task["name"], obs))
    if r.status == "verified" and len(r.plan) != task["expected_length"]:
        raise AssertionError((task["name"], "wrong cost", obs))


def _order(order):
    return "".join(d[0] if d != "restaurant" else "c" for d in order)


def _new():
    return dict.fromkeys(("cases", "verified", "unsolvable", "old_rechecks", "rollbacks",
                          "bindings", "expanded", *COUNTS, *TIMES), 0)


def _count(totals, obs, old):
    totals["cases"] += 1
    totals[obs.result.status] += 1
    totals["old_rechecks"] += int(old)
    totals["rollbacks"] += int(bool(obs.primary_failure))
    for k in ("bindings", "expanded"):
        totals[k] += getattr(obs.result, k)
    for k in (*COUNTS, *TIMES):
        totals[k] += getattr(obs, k)


def trial(data, order, arm, *, reuse=False, trace=None):
    """One independent lifetime, including cold setup and revisits of previous tasks."""
    base, deltas, tasks = data
    schedules = [active(tasks, order, i) for i in range(5)]
    stages = [4] if reuse else range(5)
    totals = _new()
    seen = set()
    start = perf_counter()
    setup_ms = 0
    for i in stages:
        begin = perf_counter()
        if reuse or i == 0:
            source = deepcopy(base)
        for d in (order if reuse else order[max(0, i - 1):i]):
            source = source.merge(deltas[d])
        session = PlannerSession(source, arm)
        setup_ms += 1000 * (perf_counter() - begin)
        for _ in range(10 if reuse else 1):
            for task in schedules[i]:
                obs = session.plan(task)
                check(task, obs)
                _count(totals, obs, task["name"] in seen)
                seen.add(task["name"])
                if trace is not None:
                    r = obs.result
                    trace.write(json.dumps([_order(order), i, arm, task["name"], r.status,
                                            r.plan, r.bindings, r.expanded, obs.generated,
                                            obs.kept, obs.primary_failure]) + "\n")
        del session
    elapsed = 1000 * (perf_counter() - start)
    return dict(order=_order(order), arm=arm, setup_ms=setup_ms, total_ms=elapsed, **totals)


def _write(path, rows):
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: round(v, 5) if isinstance(v, float) else v for k, v in row.items()})


def correctness(data, out):
    rows = []
    TRACE.parent.mkdir(exist_ok=True, parents=True)
    with TRACE.open("w", encoding="utf-8") as trace:
        for i, order in enumerate(ORDERS, 1):
            for arm in ARMS:
                r = trial(data, order, arm, trace=trace)
                rows.append({k: v for k, v in r.items() if not k.endswith("_ms")})
            if i % 4 == 0:
                print(f"Correctness {i}/{len(ORDERS)}", flush=True)
    _write(out / "correctness.csv", rows)
    export_final(data[2], out)


def export_final(tasks, out):
    """Keep one auditable S4 row if changing domain order never changes its trace."""
    final = {}
    with TRACE.open(encoding="utf-8") as trace:
        for line in trace:
            order, stage, arm, name, status, plan, bindings, expanded, made, kept, failure = json.loads(line)
            if stage == 4:
                observed = (status, plan, bindings, expanded, made, kept, failure)
                by_order = final.setdefault((arm, name), {})
                if order in by_order or (by_order and next(iter(by_order.values())) != observed):
                    raise AssertionError(f"duplicate or order-dependent S4 trace: {arm} {name}")
                by_order[order] = observed
    rows = []
    for task in tasks:
        name = task["name"]
        row = dict(name=name, split=task["split"], status=task["expected_status"],
                   steps=task.get("expected_length", ""))
        for arm in ARMS:
            versions = final[arm, name]
            if len(versions) != len(ORDERS):
                raise AssertionError(f"missing trace: {arm} {name}")
            status, plan, bindings, expanded, made, kept, failure = next(iter(versions.values()))
            if status != row["status"] or failure or len(plan) != (row["steps"] or 0):
                raise AssertionError(f"mismatched trace: {name} {arm}")
            if arm == "full":
                row["full_plan"] = " | ".join(plan)
            row.update({arm + "_bindings": bindings, arm + "_expanded": expanded,
                        arm + "_generated": made, arm + "_kept": kept})
        rows.append(row)
    _write(out / "s4.csv", rows)


def rotation(n):
    k = n % len(ARMS)
    return ARMS[k:] + ARMS[:k]


def timings(data, out):
    rows = []
    for i, order in enumerate((*ROTATIONS, DELTAS)):
        reuse = i == len(ROTATIONS)
        regime = "reuse" if reuse else "growth"
        for block in range(len(ARMS)):
            for slot, arm in enumerate(rotation(block + i)):
                gc.collect()
                rows.append(dict(regime=regime, block=block, slot=slot,
                                 **trial(data, order, arm, reuse=reuse)))
        print(f"Timing {regime} {_order(order)}", flush=True)
    _write(out / "timings.csv", rows)


def footprint(data, out):
    rows = []
    for i, order in enumerate(ROTATIONS):
        for arm in rotation(i):
            gc.collect()
            tracemalloc.start()
            try:
                r = trial(data, order, arm)
                _, peak = tracemalloc.get_traced_memory()
            finally:
                tracemalloc.stop()
            rows.append(dict(order=r["order"], arm=arm, peak_bytes=peak))
        print(f"Allocation peaks {_order(order)}", flush=True)
    _write(out / "memory.csv", rows)


def stress_test(data, out):
    base, deltas, _ = data
    source = base
    for d in DELTAS:
        source = source.merge(deltas[d])
    cases = list(stress())
    rows = []
    for block in range(len(ARMS)):
        for slot, arm in enumerate(rotation(block)):
            session = PlannerSession(source, arm)
            for t in cases:
                obs = session.plan(t)
                check(t, obs, allow_limits=True)
                r = obs.result
                rows.append(dict(block=block, slot=slot, arm=arm, family=t["family"],
                                 n=t["n"], status=r.status,
                                 steps=len(r.plan) if r.status == "verified" else "",
                                 bindings=r.bindings, expanded=r.expanded, generated=obs.generated,
                                 loaded=obs.loaded, kept=obs.kept, active_objects=obs.active_objects,
                                 total_ms=r.elapsed_ms))
    _write(out / "stress.csv", rows)


def recovery_test(data, out):
    base, deltas, tasks = data
    source = base
    for d in DELTAS:
        source = source.merge(deltas[d])
    original = relevance._select

    def lose_ground_support(groups, goals):
        if goals and isinstance(goals[0][1], tuple):
            return frozenset()
        return original(groups, goals)

    rows = []
    for arm in ("slice", "full"):
        session = PlannerSession(source, arm)
        for task in tasks:
            if task["name"] not in ("xd_serve_salad", "archive_chain", "signed_pair",
                                    "checkout_veto", "kitchen_prepare"):
                continue
            with patch.object(relevance, "_select", lose_ground_support):
                obs = session.plan(task)
            if obs.primary_failure != "invalid_slice" or obs.recovery_ms <= 0:
                raise AssertionError((task["name"], obs))
            check(task, obs, recovery=True)
            rows.append(dict(arm=arm, task=task["name"], failure=obs.primary_failure,
                             final_status=obs.result.status, recovery_ms=obs.recovery_ms,
                             total_ms=obs.result.elapsed_ms))
    _write(out / "recovery.csv", rows)


RUNS = dict(check=correctness, time=timings, stress=stress_test, memory=footprint,
            recovery=recovery_test)


def run(part, out=DEFAULT):
    out.mkdir(exist_ok=True, parents=True)
    data = inputs()
    for name, fn in RUNS.items():
        if part in ("all", name):
            fn(data, out)
            print(f"Finished {name} on Python {platform.python_version()} ({sys.platform})", flush=True)
