"""Serial, balanced end-to-end timing. All label checks are outside timed regions."""
import gc
from itertools import permutations, product
from time import perf_counter_ns
import tracemalloc

from src.experiment.p1 import _write, check
from src.experiment.p2_audit import require
from src.experiment.p2x_cases import (BLOCKS, DEPTH, FAMILIES, LOADS, MODES, ROUTES, UPDATES,
                                      WIDTHS, designs, requests, routing, versions)
from src.rewrite.routing import RoutingSession
from src.rewrite.versioned import VersionedPlanner


def _duration(start):
    return (perf_counter_ns() - start) / 1e6


def _validate(tasks, observations):
    for task, obs in zip(tasks, observations, strict=True):
        check(task, obs)
        require(obs.build_checks + obs.proof_checks + obs.dfs_checks <= 200000, "over budget")


def _cell(model, tasks, arm, block):
    offset = block % len(tasks)
    rotated = tasks[offset:] + tasks[:offset]
    start = perf_counter_ns()
    session = RoutingSession(model, arm)
    setup = _duration(start)
    obs = [session.plan(t, max_depth=DEPTH) for t in rotated]
    total = _duration(start)
    _validate(rotated, obs)
    ordered = obs[-offset:] + obs[:-offset]
    return dict(total=total, setup=setup, choice=sum(o.route_ms for o in obs),
                verify=sum(o.verify_ms for o in obs), fallback=sum(o.fallback_ms for o in obs),
                checks=sum(o.build_checks + o.proof_checks + o.dfs_checks for o in obs),
                **{f"job{i}": o.result.elapsed_ms for i, o in enumerate(ordered)})


def _stream(stream, arm):
    setup = query = diff = index = verify = 0.0
    checks = cross = same = dropped = carried = certified = fallback = 0
    start = perf_counter_ns()
    planner = VersionedPlanner(arm)
    for _, model, tasks in stream:
        update = planner.update(model)
        setup += _duration(start)
        start = perf_counter_ns()
        observations = [planner.plan(t, max_depth=DEPTH) for t in tasks]
        query += _duration(start)
        _validate(tasks, observations)
        diff += update.diff_ms
        index += update.index_ms
        carried += update.carried
        dropped += update.dropped
        for o in observations:
            cross += int(o.cache_hit == "cross")
            same += int(o.cache_hit == "same")
            certified += int(o.proof_status == "certified")
            fallback += int(bool(o.fallback_ms))
            checks += o.build_checks + o.proof_checks + o.dfs_checks
            verify += o.verify_ms
        start = perf_counter_ns()
    return dict(total=setup + query, setup=setup, query=query, verify=verify,
                diff=diff, index=index, carried=carried, dropped=dropped,
                cross=cross, same=same, certified=certified, fallback=fallback, checks=checks)


def _data(width, load):
    return [(label, m, requests(ts, load)) for label, m, ts in versions(width)]


def timing(out):
    cells = [(d, *routing(*d)) for d in designs()]
    streams = [(w, n, _data(w, n)) for w, n in product(WIDTHS, LOADS)]
    routed, revised = [], []
    orders = list(zip(permutations(ROUTES), permutations(UPDATES)))
    require(len(orders) == BLOCKS, "unbalanced")
    for block, (a, b) in enumerate(orders):
        gc.collect()
        for (family, mode, size), model, tasks in cells:
            for slot, arm in enumerate(a):
                routed.append(dict(block=block, family=family, mode=mode, size=size,
                                   slot=slot, arm=arm, **_cell(model, tasks, arm, block)))
        gc.collect()
        for width, load, stream in streams:
            for slot, arm in enumerate(b):
                revised.append(dict(block=block, width=width, load=load, slot=slot, arm=arm,
                                    **_stream(stream, arm)))
        print("timed block", block + 1, flush=True)
    for family in FAMILIES:
        _write(out / f"route_{family}.csv", [r for r in routed if r["family"] == family])
    _write(out / "updates.csv", revised)


def _peak(fn, *args):
    gc.collect()
    tracemalloc.start()
    try:
        fn(*args)
        return tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


def memory(out):
    rows = []
    for mode, arm in product(MODES, ROUTES):
        peak = _peak(_cell, *routing("grip", mode, 8), arm, 0)
        rows.append(dict(group="grip_8", condition=mode, arm=arm, peak_bytes=peak))
    for width, arm in product(WIDTHS, UPDATES):
        rows.append(dict(group="stream_6", condition=width, arm=arm,
                         peak_bytes=_peak(_stream, _data(width, 6), arm)))
    _write(out / "memory.csv", rows)
