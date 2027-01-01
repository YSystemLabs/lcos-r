"""Independent labels, negative controls and proof mutation tests for P2."""
from dataclasses import replace
from unittest.mock import patch

from src.core.local_proof import Inconclusive, Meter, check_certificate
from src.core.search import Result, search_grounded
from src.experiment.p1 import _write, check
from src.experiment.p1_cases import case
from src.experiment.p15 import source_model
from src.experiment.p15_cases import grow, heldout
from src.experiment.p2_cases import FAMILIES, switches, workload, worlds
from src.rewrite.locality import LocalSession
from src.rewrite.proof import ProofSession


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def compare(task, left, right):
    for obs in (left, right):
        check(task, obs)
        require(obs.build_checks + obs.proof_checks + obs.dfs_checks <= 200000, "budget")
    require((left.result.plan, left.result.bindings, left.result.expanded) ==
            (right.result.plan, right.result.bindings, right.result.expanded),
            (task["name"], "planning trace changed"))
    if right.result.status == "verified":
        require(not right.proof_status, "positive used local proof")


def regression(out):
    original, old = source_model()
    rows = []
    for group, model, tasks in (
            ("switch", switches(), worlds()), ("old", original, old),
            ("heldout", original, heldout())):
        full, local = LocalSession(model, "indexed"), ProofSession(model)
        for t in tasks:
            base, obs = full.plan(t), local.plan(t)
            compare(t, base, obs)
            rows.append(dict(group=group, name=t["name"], status=obs.result.status,
                             steps=t.get("expected_length", ""), proof=obs.proof_status,
                             bindings=obs.result.bindings, full=base.dfs_checks,
                             build=obs.build_checks, checks=obs.proof_checks,
                             fallback=obs.dfs_checks, states=obs.proof_states))
    _write(out / "regression.csv", rows)
    _write(out / "faults.csv", fault_trials())


def _change_rule(p, name, change):
    r = next(r for r in p.rules if r.name == name)
    return replace(p, rules=(p.rules - {r}) | {change(r)})


def _mutations(p):
    # For permit_0 the only noninitial reachable local state contains ready.
    init = p.initial & p.facts
    yield "version", replace(p, version=object())
    yield "object", replace(p, objects=frozenset({("wrong", "terminal")}))
    yield "type", replace(p, objects=frozenset({("obj", "panel")}))
    yield "initial", replace(p, initial=p.initial | p.positive)
    yield "goal", replace(p, positive=frozenset(), negative=p.positive)
    yield "omit_goal_fact", replace(p, facts=p.facts - p.positive)
    yield "omit_action", replace(p, rules=frozenset(r for r in p.rules if r.name != "prepare"))
    yield "drop_guard", _change_rule(p, "submit", lambda r: r._replace(
        yes=r.yes - {("permit", ("obj",))}))
    yield "delete_negative", _change_rule(p, "submit", lambda r: r._replace(no=frozenset()))
    yield "tamper_effect", _change_rule(p, "prepare", lambda r: r._replace(add=p.positive))
    yield "missing_initial", replace(p, states=p.states - {init})
    yield "missing_successor", replace(p, states=frozenset({init}))
    yield "goal_present", replace(p, states=p.states | {p.positive})


def _rejected(session, task, proof):
    ref, _ = session._prepare(task)
    try:
        check_certificate(ref.interpreter(), session._version, proof, Meter(100000))
    except Inconclusive as exc:
        return str(exc)
    raise AssertionError("Invalid local proof accepted")


def fault_trials():
    m, tasks = workload("permit", 0)
    s = ProofSession(m)
    t = tasks[0]
    proof = s._propose(s._prepare(t)[1], Meter(100000))
    rows = []
    for fault, bad in _mutations(proof):
        reason = _rejected(s, t, bad)
        with patch.object(s, "_propose", return_value=bad):
            o = s.plan(t)
        check(t, o)
        require(o.dfs_checks and o.proof_status == reason, (fault, o))
        rows.append(dict(fault=fault, task=t["name"], rejected=reason,
                         first=o.proof_status, final=o.result.status, steps=""))

    # Keep the input name unchanged, add a genuine escape, then try both stale
    # evidence and evidence with only its session identity replaced.
    for family in FAMILIES:
        old, neg = workload(family, 4)
        new, pos = workload(family, 4, bridge=True)
        s0, s1 = ProofSession(old), ProofSession(new)
        b0, b1 = LocalSession(old, "indexed"), LocalSession(new, "indexed")
        for t, changed in zip(neg[:2], pos[:2]):
            compare(t, b0.plan(t), s0.plan(t))
            good = s1.plan(changed)
            compare(changed, b1.plan(changed), good)
            p = s0._propose(s0._prepare(t)[1], Meter(100000))
            require(_rejected(s1, changed, p) == "wrong_version", "stale scope")
            rebound = replace(p, version=s1._version)
            rejection = _rejected(s1, changed, rebound)
            # Inject a lying planner. Full validation must find the escape,
            # then normal unfiltered retry must recover the real solution.
            calls = 0

            def fake_once(*args, **kwargs):
                nonlocal calls
                calls += 1
                if calls == 1:
                    return Result("exhausted")
                return search_grounded(*args, **kwargs)

            with patch.object(s1, "_propose", return_value=rebound), patch(
                    "src.rewrite.planner.search_grounded",
                    side_effect=fake_once):
                recovered = s1.plan(changed)
            require(recovered.primary_failure == "false_negative" and
                    recovered.proof_status == rejection and recovered.dfs_checks > 0 and
                    recovered.result.status == "verified" and
                    recovered.result.plan == good.result.plan, (t["name"], recovered))
            rows.append(dict(fault="bridge", task=t["name"], rejected=rejection,
                             first=recovered.primary_failure, final=recovered.result.status,
                             steps=len(good.result.plan)))
    return rows


def stress(out):
    rows = []

    def measure(family, n, model, tasks):
        for arm, s in (("full", LocalSession(model, "indexed")), ("local", ProofSession(model))):
            for t in tasks:
                o = s.plan(t)
                require(not o.primary_failure and o.result.status in ("unsolvable", "verification_limit")
                        and o.dfs_checks + o.build_checks + o.proof_checks <= 200000, (t["name"], o))
                rows.append(dict(family=family, n=n, task=t["name"], arm=arm, status=o.result.status,
                                 proof=o.proof_status, bindings=o.result.bindings, dfs=o.dfs_checks,
                                 build=o.build_checks, checks=o.proof_checks,
                                 rules=o.proof_rules, states=o.proof_states))

    for family in FAMILIES:
        m, tasks = workload(family, 14)
        measure(family, 14, m, tasks[:2])
    t = case("side_device", "", "r:agent target:oven side:kettle",
             "reachable r side", "powered_on target", None)
    original, _ = source_model()
    for n in (0, 4, 8, 10, 12):
        measure("side", n, grow(original, n, False), [t])
    _write(out / "stress.csv", rows)
