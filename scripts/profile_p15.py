#!/usr/bin/env python3
"""Post-hoc endpoint sensitivity. Preserve both original datasets unchanged."""
import argparse
import gc
import os
from pathlib import Path
from statistics import median
import platform
import sys
from time import perf_counter_ns

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.experiment.p1 import _write, check
from src.experiment.p15 import OUT, _measure, source_model
from src.experiment.p15_cases import fixed, grow
from src.rewrite.locality import LocalSession


def original_batch(model, block, n):
    """Instrument the original runner, including its per-call observation list."""
    stats = [0, 0, 0]

    def record(phase, info):
        if phase == "start":
            frame = sys._getframe(1)
            while frame is not None and frame.f_code.co_name != "plan":
                frame = frame.f_back
            if frame is not None:
                stats[0] = perf_counter_ns()
        elif stats[0]:
            stats[1] += perf_counter_ns() - stats[0]
            stats[2] += 1
            stats[0] = 0

    gc.callbacks.append(record)
    try:
        totals, samples = _measure(model, "indexed", fixed(), 3)
    finally:
        gc.callbacks.remove(record)
    positive = [ms for _, obs, ms in samples if obs.result.status == "verified"]
    return dict(python=platform.python_version(), seed=os.getenv("PYTHONHASHSEED"),
                block=block, modules=n, mean_positive_ms=totals["positive_ms"],
                median_positive_ms=median(positive), max_positive_ms=max(positive),
                gc_in_plan=stats[2], gc_ms_in_plan=stats[1] / 1e6)


def measure(model, block, n, collect):
    gc.collect()
    s = LocalSession(model, "indexed")
    tasks = fixed()
    pause = 0
    if collect:
        start = perf_counter_ns()
        gc.collect()
        pause = (perf_counter_ns() - start) / 1e6
    stats = [0, 0, 0]

    def record(phase, info):
        if phase == "start":
            stats[0] = perf_counter_ns()
        elif stats[0]:
            stats[1] += perf_counter_ns() - stats[0]
            stats[2] += 1
            stats[0] = 0

    gc.callbacks.append(record)
    try:
        for window, count in (("short", 3), ("later", 40)):
            elapsed = gc_inside = events = bindings = 0
            for _ in range(count):
                for i, task in enumerate(tasks):
                    stats[1] = stats[2] = 0
                    t0 = perf_counter_ns()
                    obs = s.plan(task)
                    dt = perf_counter_ns() - t0
                    if i < 4:
                        elapsed += dt
                        gc_inside += stats[1]
                        events += stats[2]
                        bindings += obs.result.bindings
                    check(task, obs)
            yield dict(python=platform.python_version(), seed=os.getenv("PYTHONHASHSEED"),
                       block=block, modules=n, collect_before=int(collect),
                       upfront_gc_ms=pause, window=window, positive_calls=count * 4,
                       positive_ms=elapsed / 1e6 / (count * 4), gc_events=events,
                       gc_ms_in_positives=gc_inside / 1e6, positive_bindings=bindings)
    finally:
        gc.callbacks.remove(record)


def main(out):
    source, _ = source_model()
    models = {i: grow(source, i, False) for i in (0, 360)}
    rows, original = [], []
    for b in range(5):
        for n in ((360, 0) if b % 2 else (0, 360)):
            original.append(original_batch(models[n], b, n))
        for collect in ((True, False) if b % 2 else (False, True)):
            for n in ((360, 0) if b % 2 else (0, 360)):
                rows.extend(measure(models[n], b, n, collect))
    out.mkdir(exist_ok=True, parents=True)
    name = f"profile-{platform.python_version()}-{os.getenv('PYTHONHASHSEED')}.csv"
    _write(out / name, rows)
    _write(out / name.replace("profile-", "batch-"), original)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT / "profiles")
    main(parser.parse_args().out)
