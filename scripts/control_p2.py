#!/usr/bin/env python3
"""Post-hoc comparison with pre-bound full traversal on the four synthetic families only."""
import argparse
from dataclasses import replace
import gc
from pathlib import Path
import sys
from time import perf_counter_ns

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.core.local_proof import Meter, _source_rules, Inconclusive
from src.experiment.p1 import _write
from src.experiment.p15 import source_model
from src.experiment.p15_cases import heldout
from src.experiment.p2 import OUT, _rotate, _ms, _measure
from src.experiment.p2_audit import compare, require
from src.experiment.p2_cases import BLOCKS, FAMILIES, SIZES, workload
from src.rewrite.locality import LocalSession
from src.rewrite.proof import ProofSession


class BoundFull(LocalSession):
    """Specialized full DFS. Operates on all facts of these unary toy domains only."""

    def __init__(self, model):
        super().__init__(model, "indexed")

    def _verify(self, ref, problem, mode, result, limit, obs):
        if result.status != "exhausted":
            return super()._verify(ref, problem, mode, result, limit, obs)
        w = ref.interpreter()
        # No implicit invariants apply to these domains. Verify that precondition
        # instead of removing checks from the general-purpose reference DFS.
        roles = {"in", "on", "holding", "hand_free", "reachable", "clean", "dirty",
                 "open", "closed", "empty", "full"}
        require(not w.sig.R_g and roles.isdisjoint(w.sig.R_b) and
                all(p.arity == 1 for p in w.sig.R_b.values()), "unsupported control domain")
        facts = {(n, (x,)) for n in w.sig.R_b for x in w.task["objects"]}
        positive = {w._fact(p, {}) for p in w.task["goal"] if not p.negated}
        negative = {w._fact(p, {}) for p in w.task["goal"] if p.negated}
        meter = Meter(limit)
        try:
            rules = tuple(_source_rules(w, facts, meter))
            require(len(rules) == len(w.sig.A_t) and len(w.task["objects"]) == 1,
                    "must retain every action")
            seen, stack = {w.initial}, [w.initial]
            while stack:
                state = stack.pop()
                if positive <= state and negative.isdisjoint(state):
                    return replace(result, status="false_negative")
                for rule in rules:
                    meter.charge()
                    if rule.yes <= state and rule.no.isdisjoint(state):
                        child = (state - rule.delete) | rule.add
                        if child not in seen:
                            seen.add(child)
                            stack.append(child)
            return replace(result, status="unsolvable")
        except Inconclusive:
            return replace(result, status="verification_limit")
        finally:
            obs.dfs_checks += meter.spent


def control(out):
    rows = []
    for b in range(BLOCKS):
        for i, n in enumerate(_rotate(SIZES, b)):
            for j, family in enumerate(_rotate(FAMILIES, b + i)):
                for linked in _rotate((0, 1), b + i + j):
                    m, tasks = workload(family, n, linked)
                    tasks = _rotate(tasks, b + i + j)
                    slot = (b + FAMILIES.index(family) + SIZES.index(n) + linked) % 2
                    row = dict(block=b, linked=linked, n=n, family=family, local_first=slot)
                    runs = []
                    for cls in _rotate((BoundFull, ProofSession), slot):
                        gc.collect()
                        start = perf_counter_ns()
                        s = cls(m)
                        ms = _ms(start)
                        records = []
                        for t in tasks:
                            start = perf_counter_ns()
                            o = s.plan(t, max_depth=12)
                            ms += _ms(start)
                            records.append(o)
                        key = "bound" if cls is BoundFull else "local"
                        row[key + "_ms"] = ms
                        row[key + "_checks"] = sum(o.dfs_checks + o.build_checks + o.proof_checks
                                                   for o in records)
                        runs.append(records)
                    for t, a, c in zip(tasks, *runs):
                        compare(t, a, c)
                    rows.append(row)
    out.mkdir(parents=True, exist_ok=True)
    _write(out / "prebound.csv", rows)


def prior(out):
    """Post-hoc transfer diagnostic. Match the main trial depth and measure both arms."""
    model, old = source_model()
    rows = []
    for b in range(BLOCKS):
        for split, cases in _rotate((("old", old), ("heldout", list(heldout()))), b):
            tasks = _rotate(cases, 7 * b)
            runs = {}
            for slot, arm in enumerate(_rotate(("full", "local"), b)):
                stats, runs[arm] = _measure(model, tasks, arm)
                rows.append(dict(block=b, split=split, arm=arm, slot=slot, **stats))
            for t, base, candidate in zip(tasks, runs["full"], runs["local"]):
                compare(t, base, candidate)
    out.mkdir(parents=True, exist_ok=True)
    _write(out / "prior.csv", rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--part", choices=("all", "prebound", "prior"), default="all")
    args = parser.parse_args()
    if args.part in ("all", "prebound"):
        control(args.out)
    if args.part in ("all", "prior"):
        prior(args.out)
