"""Untimed audit. Do not consult the support extractor or the matching index."""
from collections import Counter
from itertools import product

from src.core.local_proof import Meter, Rule, _source_rules
from src.core.reference import Reference
from src.core.search import Result
from src.experiment.p1 import _write, check
from src.experiment.p15 import source_model
from src.experiment.p15_cases import heldout
from src.experiment.p2_audit import compare, require
from src.experiment.p2_cases import switches, worlds
from src.experiment.p2x_audit import _oracle
from src.experiment.partial_cases import CORE, DEPTH, FAMILIES, JOBS, SEEDS, SIZES, attachments, workload
from src.rewrite.locality import LocalSession
from src.rewrite.partial_transfer import PartialTransferPlanner
from src.rewrite.routing import RoutingSession


def audit_certificate(world, cert, mapping):
    """Verify the transported evidence by full typed enumeration and fresh induction."""
    before = cert.scope
    obj = world.task["objects"]
    require(mapping.keys() == dict(before.objects).keys() and
            len(set(mapping.values())) == len(mapping), "invalid correspondence")
    for x, t in before.objects:
        y = mapping[x]
        require(obj.get(y) == t and (x == y or (x not in world.sig.D_t and y not in world.sig.D_t)),
                "object mismatch")

    def image(facts):
        return frozenset((p, tuple(mapping[x] for x in args)) for p, args in facts)

    facts = image(before.facts)
    states = frozenset(image(state) for state in cert.states)
    yes, no = set(), set()
    for p in world.task["goal"]:
        (no if p.negated else yes).add(world._fact(p, {}))
    require(yes == image(before.positive) and no == image(before.negative) and (yes | no) <= facts,
            "changed goal")
    initial = world.initial & facts
    require(initial == image(before.initial) and initial in states, "wrong projected initial state")

    # Enumerate every action before filtering. In particular this implementation
    # does not unify query arguments with effects to decide which bindings exist.
    meter = Meter(5_000_000)
    all_rules = list(_source_rules(world, None, meter))
    written = {world._fact(e, {})[0] for a in world.sig.A_t.values() for e in a.effects}
    retained = set()
    for r in all_rules:
        if facts.isdisjoint(r.add | r.delete):
            continue
        failed = (r.yes - world.initial) | (r.no & world.initial)
        if any(p not in written for p, _ in failed):
            continue
        require((r.yes | r.no) <= facts, "missing active precondition")
        retained.add(Rule(r.name, r.args, r.yes, r.no, r.add & facts, r.delete & facts))
    supplied = {Rule(r.name, tuple(mapping[x] for x in r.args), image(r.yes), image(r.no),
                     image(r.add), image(r.delete)) for r in before.rules}
    require(supplied == retained, "missing, extra or altered writer")
    for state in states:
        require(state <= facts and not (yes <= state and no.isdisjoint(state)), "goal in proof")
        for rule in retained:
            meter.charge()
            if rule.yes <= state and not (rule.no & state):
                after = set(state)
                after.difference_update(rule.delete)
                after.update(rule.add)
                require(frozenset(after) in states, "open successor")
    return meter.spent


def shadow(planner, model, task, obs):
    if obs.evidence_slot < 0:
        require(not obs.cache_hit, "hit without evidence")
        return 0
    cert = planner._current._evidence[obs.evidence_slot]
    mapping = dict(obs.transfer_map) if obs.cache_hit else {x: x for x, _ in cert.scope.objects}
    return audit_certificate(Reference.capture(model, task).interpreter(), cert, mapping)


def force_exhaustion(planner, task):
    """Inject a false negative before recovery. An ordinary solved plan could mask a stale hit."""
    from src.rewrite.planner import Observation
    session = planner._current
    ref, problem = session._prepare(task)
    obs = Observation()
    result = session._verify(ref, problem, session.arm, Result("exhausted"), 200000, obs)
    require(not obs.cache_hit and result.status == "false_negative", (result, obs))
    return result.status


def trials():
    for seed, family, size in product(SEEDS, FAMILIES, SIZES):
        jobs = JOBS + ("near", "shrink")
        model, tasks = workload(family, size, seed, jobs)
        bound = RoutingSession(model, "bound")
        fresh, reuse = PartialTransferPlanner(reuse=False), PartialTransferPlanner()
        fresh.update(model)
        reuse.update(model)
        for name, t in zip(jobs, tasks, strict=True):
            a, b, c = [p.plan(t, max_depth=DEPTH) for p in (bound, fresh, reuse)]
            compare(t, a, b)
            compare(t, a, c)
            oracle = _oracle(model, t, a)
            expected = name in ("grow", "blocked", "shrink")
            require(not c.cache_hit or expected, "false transfer")
            if name in ("seed", "grow", "blocked", "shrink"):
                require(c.scope_objects == CORE[family], "scope size mismatch")
            if name == "near":
                require(c.scope_objects > CORE[family], "extra writer not tracked")
            audit = shadow(reuse, model, t, c)
            require(bool(audit) == (c.result.status == "unsolvable"), "missing proof")
            forced = force_exhaustion(reuse, t) if name == "live" else ""
            yield dict(seed=seed, family=family, size=size, job=name, objects=len(t["objects"]),
                       status=c.result.status, steps=len(c.result.plan), scope=c.scope_objects,
                       rules=c.proof_rules, states=c.proof_states, possible=int(expected),
                       hit=int(bool(c.cache_hit)), forced=forced, oracle=oracle, shadow=audit,
                       support=c.build_checks, cold=b.proof_checks, reused=c.proof_checks)


def all_attachments():
    for mask, (model, base, task) in enumerate(attachments()):
        planner = PartialTransferPlanner()
        planner.update(model)
        check(base, planner.plan(base))
        obs = planner.plan(task)
        check(task, obs)
        oracle = _oracle(model, task, obs)
        expected = mask < 16
        require(bool(obs.cache_hit) == expected, ("attachment", mask))
        extra = shadow(planner, model, task, obs)
        forced = force_exhaustion(planner, task) if obs.result.status == "verified" else ""
        yield dict(mask=mask, status=obs.result.status, steps=len(obs.result.plan),
                   scope=obs.scope_objects, hit=int(bool(obs.cache_hit)), forced=forced,
                   oracle=oracle, shadow=extra)


def regression():
    original, old = source_model()
    for name, model, tasks in (("old", original, old), ("heldout", original, heldout()),
                               ("switch", switches(), worlds())):
        p = PartialTransferPlanner()
        p.update(model)
        full = LocalSession(model, "indexed")
        stats = Counter()
        for t in tasks:
            a, b = [s.plan(t, max_depth=DEPTH) for s in (full, p)]
            compare(t, a, b)
            stats["cases"] += 1
            stats[b.result.status] += 1
            stats["hits"] += int(bool(b.cache_hit))
            stats["shadow"] += shadow(p, model, t, b)
        yield dict(group=name, **stats)


def audit(out):
    for name, data in (("regression", regression()), ("attachments", all_attachments()),
                       ("trials", trials())):
        items = list(data)
        _write(out / f"{name}.csv", items)
        print("audited", name, len(items), flush=True)
