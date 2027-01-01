"""Off-clock independent audits, and a separate timed recovery path."""
from collections import Counter
from time import perf_counter_ns

from src.core.local_proof import Meter
from src.core.reference import Reference
from src.core.support import SourceSupport
from src.core.task_stream import StaleRevision
from src.experiment.early_audit import distance, packing_length
from src.experiment.incremental_cases import FAMILIES, LIMITS, SEEDS, SIZES, blocks, stream
from src.experiment.p1 import _write, check
from src.experiment.p15 import source_model
from src.experiment.p15_cases import heldout
from src.experiment.p2_audit import require
from src.experiment.p2_cases import switches, worlds
from src.experiment.partial_cases import attachments
from src.rewrite.early import CompactSession
from src.rewrite.incremental import IncrementalSession


def equivalent(task, left, right):
    for o in (left, right):
        check(task, o)
        require(o.dfs_checks + o.build_checks + o.proof_checks <= LIMITS["verification_limit"],
                "verification overrun")
        require(not o.cache_hit, "unexpected answer reuse")
    require((left.result.plan, left.result.bindings, left.result.expanded, left.kept) ==
            (right.result.plan, right.result.bindings, right.result.expanded, right.kept),
            "changed plan or search counts")


def source_check(model, task, session, obs):
    """Compare independently decoded full-source rules, not just final answers."""
    original = Reference.capture(model, task).interpreter()
    if obs.result.status == "verified":
        original.replay(obs.result.plan)
    engine = session._engine
    stored = engine.reference.world
    require(stored.initial == original.initial, "wrong source initial state")
    require(engine.planning.initial == original.initial, "wrong planning initial state")
    for name, domain in original.domains.items():
        require(stored.domains.get(name, set()) == domain, "source type domain")
    count_a, count_b = Meter(5_000_000), Meter(5_000_000)
    a = SourceSupport(original.sig).extract(original, count_a)
    b = engine._support.extract(stored, count_b)
    require(a == b, ("different scope", task["name"]))
    return dict(cases=1, verified=int(obs.result.status == "verified"),
                negative=int(obs.result.status == "unsolvable"),
                source_enumerated=count_a.spent, source_indexed=count_b.spent, rules=len(a.rules))


def regression():
    original, old = source_model()
    for group, model, cases in (("old", original, old), ("heldout", original, heldout()),
                                ("switch", switches(), worlds())):
        base, solver = CompactSession(model), IncrementalSession(model)
        counts = Counter()
        for task in cases:
            o = solver.plan(solver.load(task), **LIMITS)
            equivalent(task, base.plan(task, **LIMITS), o)
            counts.update(source_check(model, task, solver, o))
        yield dict(group=group, **counts)
    counts = Counter()
    for i, (m, _, task) in enumerate(attachments()):
        current = set(task["init"])
        if i == 0:
            base, solver = CompactSession(m), IncrementalSession(m)
            rev = solver.load(task)
        else:
            rev = solver.apply(rev, add=current - before, remove=before - current)
        before = current
        o = solver.plan(rev, **LIMITS)
        equivalent(task, base.plan(task, **LIMITS), o)
        counts.update(source_check(m, task, solver, o))
    yield dict(group="attachments", **counts)


def designs():
    for family in FAMILIES:
        for size in SIZES:
            yield family, size, True
        yield family, 1000, False


def trials():
    for family, size, background in designs():
        for seed, _ in blocks():
            m, rows = stream(family, size, seed, background=background)
            solver = IncrementalSession(m)
            base = CompactSession(m)
            counts = Counter()
            for i, frame in enumerate(rows):
                task = frame.task
                world = Reference.capture(m, task).interpreter()
                oracle = distance if family == "signal" else packing_length
                require(frame.length == oracle(world), "wrong label")
                rev = solver.apply(rev, **frame.update) if i else solver.load(task)
                o = solver.plan(rev, **LIMITS)
                equivalent(frame.expected(), base.plan(task, **LIMITS), o)
                counts.update(source_check(m, task, solver, o))
            yield dict(family=family, size=size, background=int(background), seed=seed, **counts)


def stale(function, *args):
    try:
        function(*args)
    except StaleRevision:
        return 1
    raise AssertionError("unexpected stale success")


def recovery(family, seed):
    """One intentional skipped version, stale reads/writes, bad hints and resync."""
    m, rows = stream(family, 1000, seed)
    start = perf_counter_ns()
    solver = IncrementalSession(m)
    first = solver.load(rows[0].task)
    seen = [(0, solver.plan(first, **LIMITS))]
    intermediate = solver.apply(first, **rows[1].update)
    current = solver.apply(intermediate, **rows[2].update)
    rejects = stale(solver.plan, first) + stale(solver.apply, intermediate)
    seen.append((2, solver.plan(current, **LIMITS)))
    current = solver.apply(current, **rows[3].update)
    seen.append((3, solver.plan(current, **LIMITS)))
    # The empty hint conceals a new solution. Only the snapshot is authoritative.
    current = solver.load(rows[4].task, hint={})
    seen.append((4, solver.plan(current, **LIMITS)))
    solver.invalidate()
    rejects += stale(solver.plan, current) + stale(solver.apply, current)
    last = solver.load(rows[5].task)
    rejects += stale(solver.plan, current)
    seen.append((5, solver.plan(last, **LIMITS)))
    ms = (perf_counter_ns() - start) / 1e6
    for i, obs in seen:
        check(rows[i].expected(), obs)
    routes = [o.route for _, o in seen]
    require(routes == ["snapshot", "gap", "delta", "snapshot", "snapshot"], "bad recovery")
    return dict(family=family, seed=seed, accepted=len(seen), rejected=rejects,
                rebuilds=routes.count("snapshot") + routes.count("gap"), total_ms=ms)


def drop_shortcut(solver, frame, old):
    """Corrupt only the planner's relations. The journal and source are untouched."""
    new = set(frame.task["init"]) - set(old.task["init"])
    edge, = new
    solver._engine.planning._write(edge.name, tuple(edge.args), False)


def faults():
    # Drop a critical edge in the planning index. The source must veto exhaustion.
    m, frames = stream("signal", 10, SEEDS[0])
    solver = IncrementalSession(m)
    rev = solver.load(frames[4].task)
    check(frames[4].expected(), solver.plan(rev, **LIMITS))
    drop_shortcut(solver, frames[2], frames[1])
    o = solver.plan(rev, **LIMITS)
    require(o.primary_failure == "false_negative", "missing source veto")
    check(frames[4].expected(), o, recovery=True)
    yield dict(fault="lost_only_path", status=o.result.status, first=o.primary_failure,
               returned=len(o.result.plan), minimum=7)
    # A feasible longer plan is a distinct limitation of replay-only verification.
    rev = solver.load(frames[8].task)
    check(frames[8].expected(), solver.plan(rev, **LIMITS))
    drop_shortcut(solver, frames[8], frames[7])
    o = solver.plan(rev, **LIMITS)
    world = Reference.capture(m, frames[8].task).interpreter()
    world.replay(o.result.plan)
    minimum = distance(world)
    require(minimum == 2, "shortcut label")
    yield dict(fault="lost_shortcut", status=o.result.status, first=o.primary_failure,
               returned=len(o.result.plan), minimum=minimum)


def audit(out):
    for name, rows in (("regression", regression()), ("trials", trials()), ("faults", faults())):
        data = list(rows)
        _write(out / f"{name}.csv", data)
        print("audited", name, sum(r.get("cases", 1) for r in data), flush=True)
