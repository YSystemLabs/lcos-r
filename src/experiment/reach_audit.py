"""Off-clock differential checks. No forward implementation is used by the oracles."""
from collections import Counter, defaultdict
from math import inf
from time import perf_counter_ns

from src.core.local_proof import Meter
from src.core.reference import Reference
from src.experiment.early_audit import _edges, _full_rules, distance, packing_length
from src.experiment.incremental_audit import drop_shortcut, stale
from src.experiment.incremental_cases import stream
from src.experiment.p1 import _write, check
from src.experiment.p15 import source_model
from src.experiment.p15_cases import heldout
from src.experiment.p2_audit import require
from src.experiment.p2_cases import switches, worlds
from src.experiment.partial_cases import attachments
from src.experiment.reach_cases import BLOCKS, BUDGETS, FAMILIES, SIZES, guarded, sequence
from src.experiment.transfer_cases import graphs
from src.rewrite.pass3_object_pruning import ground_slice
from src.rewrite.planner import Observation
from src.rewrite.reachability import ReachabilitySession


def closure(world, large_signal=False):
    """Materialize the full candidate set first, then fire grounded rules by missing counts."""
    # At 1,000 sites each uncut edge is exactly one statically legal relay.
    rules = list(_edges(world) if large_signal else _full_rules(world))
    growing = {world._fact(e, {})[0] for a in world.sig.A_t.values() for e in a.effects
               if not e.negated}
    facts = set(world.initial)
    waiting, missing, stack = defaultdict(list), [], []
    for i, rule in enumerate(rules):
        need = rule.yes - facts
        missing.append(len(need))
        if not need:
            stack.append(i)
        for atom in need:
            waiting[atom].append(i)
    while stack:
        rule = rules[stack.pop()]
        for atom in rule.add - facts:
            facts.add(atom)
            for i in waiting[atom]:
                missing[i] -= 1
                if missing[i] == 0:
                    stack.append(i)
    return ({f for f in facts if f[0] in growing}, tuple(r for r in rules if r.yes <= facts))


def source_projection(rules, yes, no):
    """Include both signs of every writer, independent of the planning slice."""
    by_fact = defaultdict(list)
    for rule in rules:
        for atom in rule.add | rule.delete:
            by_fact[atom].append(rule)
    todo, tracked, retained = list(yes | no), set(), set()
    while todo:
        fact = todo.pop()
        if fact in tracked:
            continue
        tracked.add(fact)
        for r in by_fact[fact]:
            if r not in retained:
                retained.add(r)
                todo.extend(r.yes | r.no)
    projected = {r._replace(add=r.add & tracked, delete=r.delete & tracked) for r in retained}
    return tracked, projected


def inspect(solver, revision, model, task, obs, *, large_signal=False, oracle=None):
    check(task, obs)
    world = Reference.capture(model, task).interpreter()
    if oracle is not None:
        require(oracle(world) == task.get("expected_length"), "independent length")
    if obs.result.status == "verified":
        world.replay(obs.result.plan)
        require(obs.proof_status == "minimum_proved", "unchecked positive")
    expected, rules = closure(world, large_signal)
    positive, negative = set(), set()
    for p in task["goal"]:
        (negative if p.negated else positive).add(world._fact(p, {}))
    selection = ground_slice(rules, positive, negative)
    engine = solver._engine
    # Filtered starts leave dormant initial truths in the authoritative index.
    # Check logical sets, not the internal representation of the queue.
    planned = set(engine.forward.parents)
    if hasattr(engine.planning, "starts"):
        planned.update(engine.planning.seeds)
    require(planned == expected, "planner fixed point")
    problem = engine.planning.problem(engine._source, task["goal"])
    actual = engine._select_moves(problem, engine.arm, Observation(), inf, BUDGETS["instance_limit"])
    require(len(actual) == len(selection) == obs.kept and set(actual) == set(selection),
            ("planning slice", task["name"]))
    support = engine._support
    support.context = revision, engine.change, Observation()
    try:
        scope = support.extract(engine.reference.world, Meter(BUDGETS["verification_limit"]))
    finally:
        support.context = None
    tracked, projected = source_projection(rules, positive, negative)
    confirmed = set(support.reached)
    if hasattr(engine.reference.world, "starts"):
        confirmed.update(engine.reference.world.seeds)
    require(confirmed == expected, "source fixed point")
    require(scope.facts == tracked and scope.rules == projected and
            scope.initial == world.initial & tracked and scope.positive == positive and
            scope.negative == negative, "incorrect projected source rules")
    return dict(cases=1, positive=int(obs.result.status == "verified"),
                negative=int(obs.result.status == "unsolvable"), facts=len(expected),
                moves=len(selection), rules=len(projected))


def prior(session=ReachabilitySession):
    model, old = source_model()
    for group, m, tasks in (("old", model, old), ("heldout", model, heldout()),
                            ("switch", switches(), worlds())):
        solver = session(m)
        c = Counter()
        for task in tasks:
            rev = solver.load(task)
            c.update(inspect(solver, rev, m, task, solver.plan(rev, **BUDGETS)))
        yield dict(group=group, **c)
    for group, pairs in (("attachments", ((m, task) for m, _, task in attachments())),
                         ("directed", graphs())):
        c = Counter()
        for i, (m, t) in enumerate(pairs):
            current = set(t["init"])
            if i == 0:
                solver = session(m)
                rev = solver.load(t)
            else:
                rev = solver.apply(rev, add=current - before, remove=before - current)
            before = current
            c.update(inspect(solver, rev, m, t, solver.plan(rev, **BUDGETS), oracle=distance))
        yield dict(group=group, **c)


def trials():
    for family in (*FAMILIES, "guarded"):
        for size in ((3,) if family == "guarded" else SIZES):
            for seed, _ in (BLOCKS[:1] if family == "guarded" else BLOCKS):
                m, rows = guarded() if family == "guarded" else sequence(family, size, seed)
                oracle = {"guarded": None, "packing": packing_length}.get(family, distance)
                solver, c = ReachabilitySession(m), Counter()
                for i, row in enumerate(rows):
                    rev = solver.apply(rev, **row.update) if i else solver.load(row.task)
                    obs = solver.plan(rev, **BUDGETS)
                    require("bypass" not in (obs.forward_mode, obs.source_forward_mode), "bypass")
                    c.update(inspect(solver, rev, m, row.expected(), obs, oracle=oracle,
                                     large_signal=family != "packing" and size == 1000))
                    if family == "ring" and row.label in ("lose_entry", "lose_seed", "cut_only_source"):
                        require(obs.forward_facts == obs.source_forward_facts == 8, "unsupported cycle")
                yield dict(family=family, size=size, seed=seed, **c)


def faults():
    model, rows = stream("signal", 10, BLOCKS[0][0])
    for fault, n, failure in (("drop_forward_seed", 4, "false_negative"),
                              ("drop_backward_shortcut", 8, "nonminimal")):
        solver = ReachabilitySession(model)
        rev = solver.load(rows[n].task)
        check(rows[n].expected(), solver.plan(rev, **BUDGETS))
        if n == 4:
            start, = [tuple(p.args) for p in rows[n].task["init"] if p.name == "seen"]
            del solver._engine.forward.parents["seen", start]
        else:
            drop_shortcut(solver, rows[8], rows[7])
        obs = solver.plan(rev, **BUDGETS)
        check(rows[n].expected(), obs, recovery=True)
        require(obs.primary_failure == failure, "no independent veto")
        clean = solver.plan(rev, **BUDGETS)
        check(rows[n].expected(), clean)
        require(clean.route == "snapshot", "damaged cache retained")
        yield dict(fault=fault, veto=obs.primary_failure, steps=len(obs.result.plan),
                   after=clean.route)


def recovery(seed):
    m, frames = sequence("ring", 1000, seed)
    start = perf_counter_ns()
    s = ReachabilitySession(m)
    r0 = s.load(frames[0].task)
    seen = [(0, s.plan(r0, **BUDGETS))]
    r1 = s.apply(r0, **frames[1].update)
    r2 = s.apply(r1, **frames[2].update)
    rejected = stale(s.plan, r0) + stale(s.apply, r1)
    seen.append((2, s.plan(r2, **BUDGETS)))
    r3 = s.apply(r2, **frames[3].update)
    seen.append((3, s.plan(r3, **BUDGETS)))
    s.invalidate()
    rejected += stale(s.plan, r3)
    r4 = s.load(frames[8].task, hint={})
    seen.append((8, s.plan(r4, **BUDGETS)))
    elapsed = (perf_counter_ns() - start) / 1e6
    for i, obs in seen:
        check(frames[i].expected(), obs)
    require([o.route for i, o in seen] == ["snapshot", "gap", "delta", "snapshot"], "recovery")
    require(all(o.forward_mode == o.source_forward_mode == "rebuild" for i, o in seen if i != 3),
            "stale forward view")
    return dict(seed=seed, accepted=len(seen), rejected=rejected, rebuilds=3, total=elapsed)


def audit(out):
    for name, cases in (("prior", prior()), ("trials", trials()), ("faults", faults())):
        rows = list(cases)
        _write(out / f"{name}.csv", rows)
        print("audit", name, sum(r.get("cases", 1) for r in rows), flush=True)
