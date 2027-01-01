"""P1.5: paired trials of automatic selection, version reuse and knowledge locality."""
from collections import Counter, defaultdict
from copy import deepcopy
import gc
import os
from pathlib import Path
import platform
from statistics import median
from time import perf_counter_ns
import tracemalloc

from src.core import Predicate
from src.experiment.p1 import _order, _write, check, inputs
from src.experiment.p1_cases import ORDERS, active
from src.experiment.p15_cases import GROWTH, fixed, grow, heldout
from src.rewrite.locality import LocalSession, STRATEGIES

OUT = Path(__file__).resolve().parents[2] / "results" / "p15"
PHASES = ("prepare_ms", "select_ms", "bfs_ms", "verify_ms")


def source_model():
    s, ds, old = inputs()
    for d in ds.values():
        s = s.merge(d)
    return s, old


def _elapsed(start):
    return (perf_counter_ns() - start) / 1e6


def _measure(model, strategy, tasks, rounds):
    """Measure session creation and whole plan() calls. Validation of labels is external."""
    gc.collect()
    start = perf_counter_ns()
    session = LocalSession(model, strategy)
    setup = _elapsed(start)
    samples = []
    for rep in range(rounds):
        for t in tasks:
            start = perf_counter_ns()
            obs = session.plan(t)
            elapsed = _elapsed(start)
            check(t, obs)
            samples.append((t, obs, elapsed))
    calls = sum(ms for _, _, ms in samples)
    pos = [ms for _, o, ms in samples if o.result.status == "verified"]
    neg = [ms for _, o, ms in samples if o.result.status == "unsolvable"]
    totals = dict(calls=len(samples), positives=len(pos), negatives=len(neg),
                  sliced=sum(o.sliced for _, o, _ in samples),
                  schemas=sum(o.schemas_visited for _, o, _ in samples),
                  generated=sum(o.generated for _, o, _ in samples),
                  kept=sum(o.kept for _, o, _ in samples),
                  expanded=sum(o.result.expanded for _, o, _ in samples),
                  bindings=sum(o.result.bindings for _, o, _ in samples),
                  setup_ms=setup, requests_ms=calls, total_ms=setup + calls,
                  positive_ms=sum(pos) / len(pos), negative_ms=sum(neg) / len(neg),
                  **{k: sum(getattr(o, k) for _, o, _ in samples) for k in PHASES})
    return totals, samples


def _rotate(seq, n):
    n %= len(seq)
    return seq[n:] + seq[:n]


def _record(registry, t, strategy, obs):
    r = obs.result
    # Every timed request must reproduce its own trace. The two controls and
    # the indexed loader must also agree exactly on the unsliced workload.
    trace = (r.status, r.plan, r.bindings, r.expanded, obs.generated, obs.kept)
    group = "unsliced" if strategy in ("p1", "snapshot", "indexed") else strategy
    key = (group, t["name"])
    if registry.setdefault(key, trace) != trace:
        raise AssertionError((key, "divergent plan or search work"))


def selection_and_reuse(out):
    model, old = source_model()
    rows, matrix = [], []
    for section, tasks, blocks in (("selection", list(heldout()), 10), ("reuse", old, 5)):
        times = defaultdict(list)
        traces, details = {}, {}
        for b in range(blocks):
            for slot, strategy in enumerate(_rotate(STRATEGIES, b)):
                totals, samples = _measure(model, strategy, _rotate(tasks, 7 * b), 1)
                rows.append(dict(section=section, block=b, slot=slot, strategy=strategy, **totals))
                for t, obs, ms in samples:
                    _record(traces, t, strategy, obs)
                    key = (strategy, t["name"])
                    times[key].append(ms)
                    detail = dict(section=section, name=t["name"], family=t.get("family", t.get("split")),
                                  strategy=strategy, status=obs.result.status,
                                  steps=len(obs.result.plan) if obs.result.status == "verified" else "",
                                  sliced=int(obs.sliced), schemas=obs.schemas_visited,
                                  loaded=obs.loaded, kept=obs.kept, bindings=obs.result.bindings,
                                  expanded=obs.result.expanded)
                    if details.setdefault(key, detail) != detail:
                        raise AssertionError(f"non-reproducible {key}")
        for k, detail in details.items():
            matrix.append(dict(**detail, median_ms=median(times[k])))
        print(f"{section}: {len(tasks)} cases x {len(STRATEGIES)} arms x {blocks} blocks", flush=True)
    _write(out / "paired.csv", rows)
    _write(out / "cases.csv", matrix)


def growth(out):
    base, _ = source_model()
    tasks = fixed()
    rows = []
    for b in range(5):
        for i, n in enumerate(_rotate(GROWTH, b)):
            for linked in _rotate((False, True), b + i):
                model = grow(base, n, linked)
                traces = {}
                for slot, strategy in enumerate(_rotate(STRATEGIES, b + GROWTH.index(n) + int(linked))):
                    totals, samples = _measure(model, strategy, tasks, 3)
                    for task, obs, _ in samples:
                        _record(traces, task, strategy, obs)
                    rows.append(dict(linked=int(linked), modules=n, actions=len(model.A_t),
                                     definitions=model.total_complexity(), block=b, slot=slot,
                                     strategy=strategy, **totals))
        print(f"growth block {b + 1}/5", flush=True)
    _write(out / "growth.csv", rows)


def memory(out):
    base, _ = source_model()
    tasks = fixed()
    rows = []
    for linked in (False, True):
        for n in (0, GROWTH[-1]):
            model = grow(base, n, linked)
            for strategy in STRATEGIES:
                gc.collect()
                tracemalloc.start()
                try:
                    s = LocalSession(model, strategy)
                    resident, setup_peak = tracemalloc.get_traced_memory()
                    tracemalloc.reset_peak()
                    for t in tasks:
                        check(t, s.plan(t))
                    _, runtime_peak = tracemalloc.get_traced_memory()
                finally:
                    tracemalloc.stop()
                del s
                rows.append(dict(linked=int(linked), modules=n, strategy=strategy,
                                 resident_bytes=resident, setup_peak_bytes=setup_peak,
                                 runtime_peak_bytes=runtime_peak))
            print(f"memory linked={linked} modules={n}", flush=True)
    _write(out / "memory.csv", rows)


def regressions(out):
    base, deltas, old = inputs()
    rows = []
    for i, order in enumerate(ORDERS):
        model = base
        totals = {s: Counter() for s in STRATEGIES}
        for stage in range(5):
            if stage:
                model = model.merge(deltas[order[stage - 1]])
            traces = {}
            for strategy in STRATEGIES:
                session = LocalSession(model, strategy)
                for task in active(old, order, stage):
                    obs = session.plan(task)
                    check(task, obs)
                    _record(traces, task, strategy, obs)
                    c = totals[strategy]
                    c[obs.result.status] += 1
                    c["sliced"] += obs.sliced
                    c["bindings"] += obs.result.bindings
        for strategy, c in totals.items():
            rows.append(dict(order=_order(order), strategy=strategy, verified=c["verified"],
                             unsolvable=c["unsolvable"], sliced=c["sliced"], bindings=c["bindings"]))
        if (i + 1) % 6 == 0:
            print(f"order checks {i + 1}/24", flush=True)
    _write(out / "orders.csv", rows)

    # Verify every added writer can become relevant under a different goal.
    model, _ = source_model()
    probes = []
    for linked in (False, True):
        session = LocalSession(grow(model, GROWTH[-1], linked), "auto")
        for i in range(GROWTH[-1]):
            t = deepcopy(fixed()[0])
            t["goal"] = [Predicate(f"logged_{i}", ["a"])]
            obs = session.plan(t)
            check(t, obs)
            if obs.result.plan != (f"inspect_{i}(a, r)",):
                raise AssertionError((i, obs))
        probes.append(dict(linked=int(linked), probes=GROWTH[-1], verified=GROWTH[-1]))
    _write(out / "probes.csv", probes)


RUNS = dict(paired=selection_and_reuse, growth=growth, memory=memory, check=regressions)


def run(part, out=OUT):
    out.mkdir(exist_ok=True, parents=True)
    print(platform.python_version(), platform.system(), "seed", os.getenv("PYTHONHASHSEED"))
    for name, fn in RUNS.items():
        if part in ("all", name):
            fn(out)
