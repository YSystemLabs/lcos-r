"""Off-clock checks for early grounding. Rebuild the comparison set from the source."""
from collections import Counter, defaultdict, deque
from math import inf

from src.core.local_proof import Meter, Rule, _source_rules
from src.core.reference import Reference
from src.experiment.early_cases import BLOCKS, JOBS, LIMITS, SIZES, workload
from src.experiment.p1 import _write, check
from src.experiment.p15 import source_model
from src.experiment.p15_cases import heldout
from src.experiment.p2_audit import require
from src.experiment.p2_cases import switches, worlds
from src.experiment.partial_cases import attachments
from src.experiment.transfer_cases import graphs
from src.rewrite.early import EarlySession
from src.rewrite.locality import LocalSession
from src.rewrite.pass3_object_pruning import ground_slice
from src.rewrite.planner import Observation


def _full_rules(world):
    written = {world._fact(e, {})[0] for a in world.sig.A_t.values() for e in a.effects}
    for rule in _source_rules(world, None, Meter(5_000_000)):
        failed = (rule.yes - world.initial) | (rule.no & world.initial)
        if all(name in written for name, _ in failed):
            yield rule


def _edges(world):
    # Linear source oracle for the fixed relay schema, including the 1,000-site case.
    for name, args in world.initial:
        if name == "link" and ("cut", args) not in world.initial:
            x, y = args
            yield Rule("relay", args, frozenset({("seen", (x,)), ("link", args)}),
                       frozenset({("cut", args)}), frozenset({("seen", (y,))}), frozenset())


def distance(world):
    """Independent graph traversal. Monotone signal makes a forbidden site unusable."""
    target, = [p.args[0] for p in world.task["goal"] if not p.negated]
    banned = {p.args[0] for p in world.task["goal"] if p.negated}
    adjacent = defaultdict(set)
    for name, args in world.initial:
        if name == "link" and ("cut", args) not in world.initial:
            adjacent[args[0]].add(args[1])
    reached = {xs[0] for name, xs in world.initial if name == "seen"}
    if reached & banned:
        return None
    q = deque((x, 0) for x in reached)
    while q:
        x, d = q.popleft()
        if x == target:
            return d
        for y in adjacent[x] - reached - banned:
            reached.add(y)
            q.append((y, d + 1))
    return None


def packing_length(world):
    facts = world.initial
    rack = world.task["goal"][0].args[0]
    slots = {p for p, args in facts if p.startswith("slot") and args[1] == rack}
    usable = {args[0] for p, args in facts if p == "supports" and args[1] == rack
              and ("charged", args[:1]) in facts and ("fault", args[:1]) not in facts}
    # One creation per slot, two distinct one-use keys and one finish operation.
    return len(slots) + 3 if len(slots) == 6 and len(usable) >= 2 else None


def check_moves(session, task, world, *, large_signal=False):
    """Compare all six fields against full-source grounding then the P1 checked slice."""
    yes, no = set(), set()
    for p in task["goal"]:
        (no if p.negated else yes).add(world._fact(p, {}))
    rules = tuple(_edges(world) if large_signal else _full_rules(world))
    expected = ground_slice(rules, yes, no)
    _, problem = session._prepare(task)
    require(problem[1:] == (world.initial, yes, no), "input mismatch")
    got = session._select_moves(problem, session.arm, Observation(), inf, LIMITS["instance_limit"])
    require(len(got) == len(expected) and set(got) == set(expected),
            ("retained move mismatch", task["name"]))
    return len(rules), len(expected)


def _regression():
    original, old = source_model()
    for group, model, tasks in (("old", original, old), ("heldout", original, heldout()),
                                ("switch", switches(), worlds())):
        full, early = LocalSession(model, "indexed"), EarlySession(model)
        stats = Counter()
        for t in tasks:
            ref, got = (p.plan(t, **LIMITS) for p in (full, early))
            for o in (ref, got):
                check(t, o)
            world = Reference.capture(model, t).interpreter()
            all_moves, kept = check_moves(early, t, world)
            stats.update(dict(cases=1, static_valid=all_moves, early=kept,
                              solved=int(got.result.status == "verified"),
                              negative=int(got.result.status == "unsolvable")))
        yield dict(group=group, **stats)


def _graphs():
    for group, items in (("attachments", ((m, t) for m, _, t in attachments())),
                         ("directed", graphs())):
        previous, stats = None, Counter()
        for model, task in items:
            if previous is not model:
                previous, session = model, EarlySession(model)
            obs = session.plan(task, **LIMITS)
            check(task, obs)
            world = Reference.capture(model, task).interpreter()
            require(distance(world) == task.get("expected_length"), "distance")
            before, after = check_moves(session, task, world)
            stats[group, obs.result.status, len(obs.result.plan), "count"] += 1
            stats[group, obs.result.status, len(obs.result.plan), "all"] += before
            stats[group, obs.result.status, len(obs.result.plan), "early"] += after
        for g, status, steps, tag in sorted(stats):
            if tag == "count":
                yield dict(group=g, status=status, steps=steps,
                           cases=stats[g, status, steps, tag], static_valid=stats[g, status, steps, "all"],
                           early=stats[g, status, steps, "early"])


def _trials():
    for family in JOBS:
        jobs = JOBS[family] + (("incoming",) if family == "signal" else ())
        for size in SIZES:
            for seed, _ in BLOCKS:
                model, tasks = workload(family, size, seed, jobs)
                session = EarlySession(model)
                for job, t in zip(jobs, tasks, strict=True):
                    o = session.plan(t, **LIMITS)
                    check(t, o)
                    w = Reference.capture(model, t).interpreter()
                    length = distance(w) if family == "signal" else packing_length(w)
                    require(length == t.get("expected_length"), "independent length")
                    before, after = check_moves(session, t, w, large_signal=family == "signal" and size > 100)
                    require(after == o.kept, "action count mismatch")
                    if job.startswith("fixed"):
                        k = {"signal": 7, "packing": 9}[family]
                        require((o.generated, o.kept, o.active_objects) == (k, k, 8), "fixed scope")
                    if job == "incoming":
                        require(o.active_objects == size and o.kept == size - 1, "incoming chain")
                    yield dict(family=family, size=size, seed=seed, job=job, status=o.result.status,
                               steps=length, static_valid=before, generated=o.generated, kept=after,
                               objects=o.active_objects, bindings=o.result.bindings, probes=o.join_probes)


def audit(out):
    for name, rows in (("regression", _regression()), ("graphs", _graphs()), ("trials", _trials())):
        items = list(rows)
        _write(out / f"{name}.csv", items)
        print("audited", name, sum(x.get("cases", 1) for x in items), flush=True)
