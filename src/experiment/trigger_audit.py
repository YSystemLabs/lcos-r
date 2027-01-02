"""Off-clock checks against full snapshots, grounded closure and independent graph distances."""
from collections import Counter, defaultdict, deque
from copy import copy

from src.core.reference import Reference
from src.experiment.early_audit import distance, packing_length
from src.experiment.p1 import check
from src.experiment.p2_audit import require
from src.experiment.reach_audit import inspect, prior
from src.experiment.reach_cases import BUDGETS, guarded
from src.experiment.trigger_cases import DESIGNS, GRID, SEEDS, gated, grid, pulse, workload
from src.rewrite.reachability import ReachabilitySession


def force_saturation(model):
    """Exercise both trigger indexes even on tiny cases that would finish in the probe."""
    session = ReachabilitySession(model, "trigger")
    e = session._engine
    e.probe = e._support.probe = False
    e.forward.limit = e._support.limit = 40_000
    return session


def exact():
    yield from prior(force_saturation)
    for name, (m, rows) in (("guarded", guarded()), ("gated_small", gated(108, SEEDS[0])),
                            ("pulse_small", pulse(48, SEEDS[0], 12))):
        session, counts = force_saturation(m), Counter()
        for i, frame in enumerate(rows):
            rev = session.apply(rev, **frame.update) if i else session.load(frame.task)
            o = session.plan(rev, **BUDGETS)
            require("bypass" not in (o.forward_mode, o.source_forward_mode), "partial saturation")
            counts.update(inspect(session, rev, m, frame.expected(), o))
        yield dict(group=name, **counts)


def graph(world, energy):
    """Handwritten semantics for the two graph models, including disjoint join decoys."""
    initial = world.initial
    name = "energy" if energy else "seen"
    starts = {xs[0] for p, xs in initial if p == name}
    edges = defaultdict(set)
    for p, pair in initial:
        if energy and p == "lane":
            x, y = pair
            if (("permit", pair) in initial and ("test", (x, x)) in initial
                    and ("stop", pair) not in initial):
                edges[x].add(y)
        if not energy and p == "link" and ("cut", pair) not in initial:
            edges[pair[0]].add(pair[1])
    hops = dict.fromkeys(starts, 0)
    q = deque(starts)
    while q:
        x = q.popleft()
        for y in edges.get(x, ()):
            if y not in hops:
                hops[y] = hops[x] + 1
                q.append(y)
    # With one positive goal, moving one token along a shortest path suffices.
    # The monotone relay tasks can also have a forbidden vertex.
    length = hops.get(world.task["goal"][0].args[0]) if energy else distance(world)
    return length, {(name, (x,)) for x in starts if x in edges}, {(name, (x,)) for x in hops}


def compare(session, model, frame, o, family):
    check(frame.expected(), o)
    world = Reference.capture(model, frame.task).interpreter()
    e = session._engine
    a, b = e.planning, e.reference.world
    require(world.initial == a.initial == b.initial, "incorrectly applied writes")
    if o.result.status == "verified":
        world.replay(o.result.plan)
        require(o.proof_status == "minimum_proved", "shortest not confirmed")
    else:
        require(o.proof_status == "support_proved", "missing negative certificate")
    # Full fresh evaluation of each side's seed set, on the same current relations.
    for view, rules in ((a, e.planner_triggers), (b, e.source_triggers)):
        fresh = copy(view)
        copy(rules).update(fresh, "snapshot", None, True)
        require(fresh.starts == view.starts and fresh.starts is not view.starts, "start drift")
    if family == "packing":
        require(packing_length(world) == frame.length, "packing label")
        return
    length, starts, facts = graph(world, family == "gated")
    require(length == frame.length, ("graph label", family, frame.label))
    require(a.starts == starts == b.starts, ("static witnesses", family, frame.label))
    if o.forward_mode in ("rebuild", "delta"):
        require(set(e.forward.parents) | a.seeds == facts, "planner propagation")
    if o.source_forward_mode in ("rebuild", "delta"):
        require(e._support.reached | b.seeds == facts, "source propagation")


def trials():
    for f, n in DESIGNS:
        for seed in SEEDS:
            model, frames = workload(f, n, seed)
            session = ReachabilitySession(model, "trigger")
            counts = Counter()
            for i, row in enumerate(frames):
                rev = session.apply(rev, **row.update) if i else session.load(row.task)
                o = session.plan(rev, **BUDGETS)
                compare(session, model, row, o, f)
                counts.update(cases=1, positive=int(o.result.status == "verified"),
                              negative=int(o.result.status == "unsolvable"),
                              starts=o.starts, source_starts=o.source_starts, kept=o.kept,
                              rules=o.proof_rules)
            yield dict(family=f, size=n, seed=seed, **counts)


def sweep():
    for i, (count, active, degree) in enumerate(GRID):
        m, task = grid(SEEDS[0], count, active, degree)
        s = ReachabilitySession(m, "trigger")
        o = s.plan(s.load(task), **BUDGETS)
        w = Reference.capture(m, task).interpreter()
        require(distance(w) is None and o.result.status == "unsolvable"
                and o.proof_status == "support_proved" and not o.primary_failure, "sweep result")
        require(o.starts == o.source_starts == 1 + active, "start count")
        yield dict(case=i, seeds=count, active=active, degree=degree,
                   starts=o.starts, source_starts=o.source_starts,
                   reviewed=o.trigger_reviewed, source_reviewed=o.source_trigger_reviewed,
                   rows=o.trigger_rows, source_rows=o.source_trigger_rows,
                   overflow=o.trigger_overflow, source_overflow=o.source_trigger_overflow,
                   planner=o.forward_mode, source=o.source_forward_mode,
                   forward=o.forward_checks, source_forward=o.source_forward_checks,
                   kept=o.kept, rules=o.proof_rules)


def faults():
    m, rows = pulse(56, SEEDS[0], 12)
    for allow_old, veto in ((False, "false_negative"), (True, "nonminimal")):
        t = rows[1].expected()
        if allow_old:
            t = dict(t, goal=[p for p in t["goal"] if not p.negated])
        s = ReachabilitySession(m, "trigger")
        rev = s.load(t)
        check(t, s.plan(rev, **BUDGETS))
        e = s._engine
        seed = next(f for f in e.planning.starts if f[1][0].startswith("aux"))
        e.forward.reset()
        e.planning.starts.remove(seed)
        require(seed in e.reference.world.starts, "shared start set")
        o = s.plan(rev, **BUDGETS)
        check(t, o, recovery=True)
        require(o.primary_failure == veto, ("missed veto", veto, o.primary_failure))
        clean = s.plan(rev, **BUDGETS)
        check(t, clean)
        require(clean.route == "snapshot", "failed invalidation")
        yield dict(removed=seed[1][0], original=7 if allow_old else "unsolvable",
                   veto=veto, corrected=len(o.result.plan), next_route=clean.route)
