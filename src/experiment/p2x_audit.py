"""Off-clock comparisons against original DFS, hand labels and fresh revision indices."""
from src.core.local_proof import Meter, check_certificate
from src.core.reference import Reference
from src.experiment.p1 import _write
from src.experiment.p15 import source_model
from src.experiment.p15_cases import heldout
from src.experiment.p2_audit import compare, require
from src.experiment.p2_cases import switches, worlds
from src.experiment.p2x_cases import DEPTH, ROUTES, UPDATES, WIDTHS, designs, routing, versions
from src.rewrite.locality import LocalSession
from src.rewrite.routing import RoutingSession
from src.rewrite.versioned import VersionedPlanner


def _oracle(model, task, obs):
    source = Reference.capture(model, task).interpreter()
    if task["expected_status"] == "verified":
        source.replay(obs.result.plan)
        return 0
    require(source.reachability(5_000_000) == "unreachable", ("oracle", task["name"]))
    return source.reachability_checks


def _prior():
    model, old = source_model()
    for group, m, tasks in [("old", model, old), ("heldout", model, heldout()),
                            ("switch", switches(), worlds())]:
        full = LocalSession(m, "indexed")
        arms = [RoutingSession(m, policy) for policy in ROUTES]
        for t in tasks:
            ref = full.plan(t, max_depth=DEPTH)
            bound, local, auto = [s.plan(t, max_depth=DEPTH) for s in arms]
            for obs in (bound, local, auto):
                compare(t, ref, obs)
            yield dict(group=group, name=t["name"], status=auto.result.status,
                       steps=len(auto.result.plan), route=auto.route, omitted=auto.omitted,
                       source=ref.dfs_checks, bound=bound.dfs_checks, local=local.proof_status)


def _routing():
    for family, mode, size in designs():
        model, tasks = routing(family, mode, size)
        arms = [RoutingSession(model, policy) for policy in ROUTES]
        for i, task in enumerate(tasks):
            bound, local, auto = [s.plan(task, max_depth=DEPTH) for s in arms]
            compare(task, bound, local)
            compare(task, bound, auto)
            checks = _oracle(model, task, bound)
            if checks:
                require(auto.route == ("local" if auto.omitted >= 5 else "bound"), "bad route")
                require(bound.dfs_checks > checks, "expected one binding pass")
            else:
                require(not (auto.route or bound.route or local.route), "routed positive")
            yield dict(family=family, mode=mode, size=size, job=i, status=auto.result.status,
                       steps=len(auto.result.plan), source=checks, bound=bound.dfs_checks,
                       local=local.proof_status, build=local.build_checks, proof=local.proof_checks,
                       fallback=local.dfs_checks, omitted=auto.omitted, route=auto.route)


def _check_index(full, candidate):
    def contents(s):
        idx = s._index
        return dict(idx._pre), {k: frozenset(v) for k, v in idx._writers.items()}
    require(contents(full) == contents(candidate), "signed index mismatch")


# Hand-expected invalidations before any search can hide a stale result.
_RESET = {"narrow", "restore", "redirect", "reset_alias"}
_DIRTY = {"supply": {0}, "relax": {1}, "shortcut": {2}, "retarget": {3},
          "new_dependency": {4}, "supply_dependency": {4}}


def _versions(width):
    engines = [VersionedPlanner(p) for p in UPDATES]
    prev_negative = set()
    for seq, (label, model, tasks) in enumerate(versions(width)):
        updates = [s.update(model) for s in engines]
        cold, keep, both = [s._current for s in engines]
        keys = [cold._prepare(t)[0].cache_key() for t in tasks]
        carry = set() if label in _RESET else prev_negative - _DIRTY.get(label, set())
        require(not cold._cache, "flush retained evidence")
        for candidate in (keep, both):
            _check_index(cold, candidate)
            require(set(candidate._cache) == {keys[i] for i in carry}, (label, "stale or lost evidence"))
        for i, t in enumerate(tasks):
            rechecked = 0
            for candidate in (keep, both):
                if i in carry:
                    # Check every semantic obligation on a fresh new-version world.
                    # Supply the origin token only for this offline audit. No retagging.
                    proof = candidate._cache[keys[i]]
                    require(proof.version is not candidate._version, "silently retagged")
                    meter = Meter(200000)
                    require(check_certificate(Reference.capture(model, t).interpreter(),
                                              proof.version, proof, meter), "transfer failed")
                    rechecked += meter.spent
            a, b, c = [s.plan(t, max_depth=DEPTH) for s in engines]
            compare(t, a, b)
            compare(t, a, c)
            require(b.cache_hit == c.cache_hit == ("cross" if i in carry else ""), label)
            checks = _oracle(model, t, a)
            yield dict(width=width, version=seq, edit=label, lane=i, status=a.result.status,
                       steps=len(a.result.plan), changed=int(seq > 0 and (i in prev_negative) != bool(checks)),
                       index=updates[-1].index, dropped=int(i in prev_negative and i not in carry),
                       hit=c.cache_hit, shadow_checks=rechecked, source=checks,
                       fresh_checks=a.build_checks + a.proof_checks + a.dfs_checks,
                       both_checks=c.build_checks + c.proof_checks + c.dfs_checks)
        prev_negative = {i for i, t in enumerate(tasks) if t["expected_status"] == "unsolvable"}


def audit(out):
    for name, rows, count in [("prior", _prior(), 415), ("cases", _routing(), 180),
                              ("history", (r for w in WIDTHS for r in _versions(w)), 192)]:
        data = list(rows)
        require(len(data) == count, name)
        _write(out / (name + ".csv"), data)
        print("checked", name, count, flush=True)
