#!/usr/bin/env python3
"""Independently check grouped filtering, interrupted probes and stale-decision recovery."""
import argparse
from collections import Counter
from math import inf
from pathlib import Path
from random import Random
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.audit_terminal import audit
from src.core.local_proof import Meter
from src.core.reference import Reference
from src.experiment.early_audit import _full_rules, distance
from src.experiment.p1 import check, _write
from src.experiment.p1_cases import atoms, case
from src.experiment.p2_audit import require
from src.experiment.reach_audit import closure, source_projection
from src.experiment.reach_cases import BUDGETS
from src.experiment.reuse_cases import SEEDS
from src.experiment.transfer_cases import graphs
from src.experiment.trigger_cases import grid
from src.rewrite.pass3_object_pruning import ground_slice
from src.rewrite.planner import Observation
from src.rewrite.reachability import ReachabilitySession


def resume_audit():
    """Exercise continuation in dense cases by setting only the forward allowance to zero."""
    model, _ = next(graphs())
    s = ReachabilitySession(model, "combined", forward_limit=0)
    names = "abcdefgh"
    choices = [(x, y) for x in names for y in names if x != y]
    rng, counts = Random(SEEDS[0]), Counter()
    for i in range(256):
        edges = rng.sample(choices, 14 + i % 35)
        blocked = rng.sample(edges, i % 7)
        init = (["seen a"] + [f"link {x} {y}" for x, y in edges] +
                [f"cut {x} {y}" for x, y in blocked])
        goal = "arrived h" + (", !seen d" if i % 2 else "")
        task = case("resume", "", " ".join(f"{x}:site" for x in names), ", ".join(init), goal, None)
        world = Reference.capture(model, task).interpreter()
        length = distance(world)
        task.update(expected_status="verified" if length is not None else "unsolvable",
                    expected_length=length)
        now = set(task["init"])
        r = s.apply(r, add=now - old, remove=old - now, goal=task["goal"]) if i else s.load(task)
        old = now
        o = s.plan(r, **BUDGETS)
        check(task, o)
        if length is not None:
            world.replay(o.result.plan)
        require(o.proof_status == ("minimum_proved" if length is not None else "support_proved"),
                "unexpected proof path")
        rules = tuple(_full_rules(world))
        yes, no = set(), set()
        for p in task["goal"]:
            (no if p.negated else yes).add(world._fact(p, {}))
        e, probe = s._engine, Observation()
        problem = e.planning.problem(e._source, task["goal"])
        selected = e._select_moves(problem, e.arm, probe, inf, BUDGETS["instance_limit"])
        # A completely empty queue can saturate even with a zero cap.
        narrow = closure(world)[1]
        use = rules if probe.forward_mode in ("backward", "bypass") else narrow
        require(set(selected) == set(ground_slice(use, yes, no)), "resumed planner lost moves")
        support = e._support
        support.context = r, e.change, probe
        try:
            scope = support.extract(e.reference.world, Meter(BUDGETS["verification_limit"]))
        finally:
            support.context = None
        use = rules if probe.source_forward_mode in ("backward", "bypass") else narrow
        facts, expected = source_projection(use, yes, no)
        require(scope.facts == facts and scope.rules == expected and scope.initial == world.initial & facts,
                "resumed source scope")
        require((o.resumed, o.source_resumed) == (probe.resumed, probe.source_resumed),
                "changed continuation")
        counts.update(cases=1, positive=int(length is not None), negative=int(length is None),
                      planner=int(o.resumed == 16), source=int(o.source_resumed == 32))
    require(counts["planner"] and counts["source"], "no continuation")
    return dict(counts)


def faults(strategy="combined"):
    """Ignore the first new exit on the planner only. The source must reject both wrong answers."""
    model, base = grid(SEEDS[0], 8, 1, 1)
    dest = next(p.args[1] for p in base["init"] if p.name == "link" and p.args[0].startswith("aux"))
    goal = next(p.args[0] for p in base["goal"] if not p.negated)
    for old, veto in (("unsolvable", "verification_limit"), ("unsolvable", "false_negative"),
                      ("7", "nonminimal")):
        task = dict(base, goal=base["goal"] if old == "unsolvable" else
                    [p for p in base["goal"] if not p.negated])
        s = ReachabilitySession(model, strategy)
        s._engine.repair_projected = veto != "verification_limit"
        r = s.load(task)
        before = s.plan(r, **BUDGETS)
        require(not before.primary_failure and before.terminal_skips == 1, "fault setup")
        require(before.result.status == "unsolvable" if old == "unsolvable" else len(before.result.plan) == 7,
                "initial answer")
        r = s.apply(r, add=atoms(f"link {dest} {goal}"))
        e = s._engine
        e._prepare(s._store)
        require(dest in e.planning.leaves.pending and dest in e.reference.world.leaves.unchecked,
                "missed notification")
        e.planning.leaves.pending.remove(dest)
        require(dest in e.reference.world.leaves.unchecked, "cross-contamination")
        o = s.plan(r, **BUDGETS)
        expected = dict(task, expected_status="verified", expected_length=2)
        if veto == "verification_limit":
            require(o.result.status == veto and o.proof_status == "projected_goal", "old fallback")
            # Deliberately abandon the damaged session after observing the old failure.
            r = s.load(dict(task, init=task["init"] + atoms(f"link {dest} {goal}")))
        else:
            check(expected, o, recovery=True)
            require(o.primary_failure == veto, ("veto", o.primary_failure))
        cost = o.build_checks + o.proof_checks + o.dfs_checks
        require(cost <= BUDGETS["verification_limit"], "repair budget")
        clean = s.plan(r, **BUDGETS)
        check(expected, clean)
        require(clean.route == ("snapshot" if veto == "verification_limit" else "gap"), "stale state survived")
        yield dict(original=old, veto=veto, status=o.result.status, proof=o.proof_status,
                   corrected=len(o.result.plan), checks=cost, next_route=clean.route)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    out = parser.parse_args().out
    out.mkdir(parents=True, exist_ok=True)
    _write(out / "faults.csv", list(faults()))
    _write(out / "resume.csv", [resume_audit()])
    _write(out / "graphs.csv", list(audit("combined")))
    print("Validated graphs, reverse continuation and injected faults", out)
