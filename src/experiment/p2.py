"""P2 block-paired cost of independently checking local absence."""
import gc
from dataclasses import replace
from itertools import permutations
from pathlib import Path
from time import perf_counter_ns
import tracemalloc

from src.experiment.p1 import _write, check
from src.experiment.p2_audit import compare, regression, require, stress
from src.experiment.p2_cases import ARMS, BLOCKS, FAMILIES, SIZES, workload
from src.rewrite.locality import LocalSession
from src.rewrite.proof import ProofSession


OUT = Path(__file__).resolve().parents[2] / "results" / "p2"


class DamageFirst(ProofSession):
    """Fault-control arm. Remove the initial state of the first proposed proof."""

    def __init__(self, model):
        super().__init__(model)
        self.inject = True

    def _propose(self, problem, meter):
        p = super()._propose(problem, meter)
        if self.inject:
            self.inject = False
            return replace(p, states=p.states - {p.initial & p.facts})
        return p


def _session(model, arm):
    if arm == "full":
        return LocalSession(model, "indexed")
    return (DamageFirst if arm == "damaged" else ProofSession)(model)


def _rotate(seq, k):
    i = k % len(seq)
    return seq[i:] + seq[:i]


def _ms(start):
    return (perf_counter_ns() - start) / 1e6


def _measure(model, tasks, arm):
    gc.collect()
    start = perf_counter_ns()
    session = _session(model, arm)
    setup = _ms(start)
    samples = []
    for t in tasks:
        start = perf_counter_ns()
        o = session.plan(t, max_depth=12)
        elapsed = _ms(start)
        check(t, o)
        samples.append((o, elapsed))
    pos = sum(ms for o, ms in samples if o.result.status == "verified")
    neg = sum(ms for o, ms in samples if o.result.status == "unsolvable")
    observations = [o for o, _ in samples]
    failures = [o.proof_status for o in observations if o.proof_status not in ("", "certified")]
    if arm == "damaged":
        require(failures and failures[0] == "missing_start", "damaged certificate passed")
    stats = dict(setup_ms=setup, pos_ms=pos, neg_ms=neg, total_ms=setup + pos + neg,
                 positive=sum(o.result.status == "verified" for o in observations),
                 negative=sum(o.result.status == "unsolvable" for o in observations),
                 certified=sum(o.proof_status == "certified" for o in observations),
                 fallbacks=len(failures), reasons="|".join(failures),
                 bindings=sum(o.result.bindings for o in observations),
                 **{k: sum(getattr(o, k) for o in observations) for k in (
                     "prepare_ms", "select_ms", "bfs_ms", "verify_ms", "build_ms", "check_ms",
                     "fallback_ms", "dfs_checks", "build_checks", "proof_checks", "proof_states")})
    return stats, observations


def paired(out):
    rows = [[], []]
    orders = list(permutations(ARMS))
    for block in range(BLOCKS):
        for i, n in enumerate(_rotate(SIZES, block)):
            for j, family in enumerate(_rotate(FAMILIES, block + i)):
                for linked in _rotate((0, 1), block + i + j):
                    m, tasks = workload(family, n, linked)
                    tasks = _rotate(tasks, block + i + j)
                    order = orders[(block + SIZES.index(n) + FAMILIES.index(family) + linked)
                                   % len(orders)]
                    runs = {}
                    for slot, arm in enumerate(order):
                        stats, runs[arm] = _measure(m, tasks, arm)
                        rows[linked].append(dict(block=block, family=family, n=n, slot=slot,
                                                 arm=arm, first=tasks[0]["name"], **stats))
                    for k, t in enumerate(tasks):
                        for arm in ("local", "damaged"):
                            compare(t, runs["full"][k], runs[arm][k])
        print(f"paired {block + 1}/{BLOCKS}", flush=True)
    for linked, data in enumerate(rows):
        _write(out / ("linked.csv" if linked else "independent.csv"), data)


def memory(out):
    rows = []
    for linked in (0, 1):
        for n in SIZES:
            for family in FAMILIES:
                m, tasks = workload(family, n, linked)
                for arm in ARMS:
                    gc.collect()
                    tracemalloc.start()
                    try:
                        s = _session(m, arm)
                        _, setup = tracemalloc.get_traced_memory()
                        tracemalloc.reset_peak()
                        for t in tasks:
                            check(t, s.plan(t, max_depth=12))
                        _, peak = tracemalloc.get_traced_memory()
                    finally:
                        tracemalloc.stop()
                    del s
                    rows.append(dict(linked=linked, n=n, family=family, arm=arm,
                                     setup_bytes=setup, runtime_bytes=peak))
    _write(out / "memory.csv", rows)


RUNS = {"check": regression, "stress": stress, "paired": paired, "memory": memory}
