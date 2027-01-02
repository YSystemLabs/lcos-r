#!/usr/bin/env python3
"""Force terminal pruning on finite graphs and compare with independently grounded rules."""
import argparse
from collections import Counter
from math import inf
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.core.local_proof import Meter
from src.core.reference import Reference
from src.experiment.early_audit import distance
from src.experiment.p1 import check, _write
from src.experiment.p1_cases import atoms
from src.experiment.p2_audit import require
from src.experiment.partial_cases import attachments
from src.experiment.reach_audit import closure, source_projection
from src.experiment.reach_cases import BUDGETS
from src.experiment.transfer_cases import graphs
from src.rewrite.pass3_object_pruning import ground_slice
from src.rewrite.planner import Observation
from src.rewrite.reachability import ReachabilitySession


def audit(strategy="terminal"):
    for group, pairs in (("single", graphs()), ("moving", graphs()),
                         ("cold_single", graphs()), ("cold_moving", graphs()),
                         ("attachments", ((m, t) for m, _, t in attachments()))):
        counts = Counter()
        for i, (m, task) in enumerate(pairs):
            if group.endswith("moving"):
                task = dict(task, init=task["init"] + atoms("seen " + "bcd"[(i // 5) % 3]),
                            goal=atoms("arrived " + "dcba"[(i // 3) % 4]))
            w = Reference.capture(m, task).interpreter()
            d = distance(w)
            if group.endswith("moving"):
                task.update(expected_length=d, expected_status="unsolvable" if d is None else "verified")
            require(d == task.get("expected_length"), "graph oracle")
            now = set(task["init"])
            if i == 0:
                s = ReachabilitySession(m, strategy)
                e = s._engine
                # Suppress just the short reverse probe so these tiny graphs
                # exercise the new code. Keep both 64-operation caps.
                e.probe = e._support.probe = False
            if i == 0 or group.startswith("cold_"):
                rev = s.load(task)
            else:
                rev = s.apply(rev, add=now - previous, remove=previous - now, goal=task["goal"])
            previous = now
            obs = s.plan(rev, **BUDGETS)
            check(task, obs)
            if d is not None:
                w.replay(obs.result.plan)
                require(obs.proof_status == "minimum_proved", "shortest")
            else:
                require(obs.proof_status == "support_proved", "negative")
            truth, rules = closure(w)
            pos = {w._fact(p, {}) for p in task["goal"] if not p.negated}
            neg = {w._fact(p, {}) for p in task["goal"] if p.negated}
            # Skipped leaves may be true in the complete relaxation. They may
            # not be targets or have outgoing rows, even blocked ones.
            outgoing = {("seen", xs[:1]) for p, xs in w.initial if p == "link"}
            problem = e.planning.problem(e._source, task["goal"])
            selected = e._select_moves(problem, e.arm, Observation(), inf, BUDGETS["instance_limit"])
            support = e._support
            support.context = rev, e.change, Observation()
            try:
                scope = support.extract(e.reference.world, Meter(BUDGETS["verification_limit"]))
            finally:
                support.context = None
            if obs.forward_mode != "bypass":
                active = set(e.forward.parents) | e.planning.seeds
                require(active <= truth and not (truth - active) & (pos | neg | outgoing), "planner omission")
                require(set(selected) == set(ground_slice(rules, pos, neg)), "planner moves")
            if support.version is rev:
                active = support.reached | e.reference.world.seeds
                require(active <= truth and not (truth - active) & (pos | neg | outgoing), "source omission")
                facts, projected = source_projection(rules, pos, neg)
                require(scope.facts == facts and scope.rules == projected, "source coverage")
            counts.update(cases=1, positive=int(d is not None), negative=int(d is None),
                          omitted=int(e.forward.omitted), source_omitted=int(support.omitted),
                          bypass=int(obs.forward_mode == "bypass"),
                          source_bypass=int(support.version is not rev))
        yield dict(group=group, **counts)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    folder = p.parse_args().out
    folder.mkdir(parents=True, exist_ok=True)
    rows = list(audit())
    _write(folder / "audit.csv", rows)
    print(rows)
