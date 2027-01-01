"""Offline oracles. None of these reconstruction costs enter the benchmark."""
from collections import Counter, defaultdict
from itertools import permutations, product
from math import factorial

from src.core.local_proof import Certificate, Meter, Rule, check_certificate
from src.core.reference import Reference
from src.core.renaming import equivalent
from src.experiment.p1 import _write, check
from src.experiment.p15 import source_model
from src.experiment.p15_cases import heldout
from src.experiment.p2_audit import compare, require
from src.experiment.p2_cases import switches, worlds
from src.experiment.p2x_audit import _oracle
from src.experiment.transfer_cases import (DEPTH, FAMILIES, MODES, SEEDS, graphs,
                                           renamed_prior, stream)
from src.rewrite.locality import LocalSession
from src.rewrite.transfer import TransferPlanner, partition, proposals
from src.rewrite.versioned import VersionedPlanner


def raw(task):
    def literals(group):
        return frozenset((atom.name, tuple(atom.args), atom.negated) for atom in task[group])
    return frozenset(task["objects"].items()), literals("init"), literals("goal")


def exhaustive(key, fixed):
    """Independent oracle. Try all type-respecting orders, never use matcher buckets."""
    groups = defaultdict(list)
    for x, t in key[0]:
        groups[t, x if x in fixed else ""].append(x)
    labels = sorted(groups)
    classes = tuple((label, len(groups[label])) for label in labels)
    # The oracle is exclusively for the small fixed experiments.
    count = 1
    for _, size in classes:
        count *= factorial(size)
    require(count <= 720, "large diagnostic orbit")
    best = None
    rows = [(i, p, neg, args) for i in (1, 2) for p, args, neg in key[i]]
    for order in product(*(permutations(groups[label]) for label in labels)):
        number = {obj: i for i, obj in enumerate(x for part in order for x in part)}
        code = sorted((i, p, neg, tuple(number[x] for x in args)) for i, p, neg, args in rows)
        if best is None or code < best:
            best = code
    return classes, tuple(best)


def translated(proof, mapping):
    """Actually transport every field for audit, without using planner transitions."""
    def args(xs):
        return tuple(mapping[x] for x in xs)

    def image(facts):
        return frozenset((name, args(xs)) for name, xs in facts)

    rules = frozenset(Rule(r.name, args(r.args), image(r.yes), image(r.no),
                           image(r.add), image(r.delete)) for r in proof.rules)
    return Certificate(proof.version, frozenset((mapping[x], t) for x, t in proof.objects),
                       image(proof.initial), image(proof.positive), image(proof.negative),
                       image(proof.facts), rules, frozenset(image(s) for s in proof.states))


def shadow(rev, task, obs):
    """Reconstruct the origin key using the inverse of the witnessed substitution."""
    key = raw(task)
    if obs.transfer_map:
        f = dict(obs.transfer_map)
        inv = {y: x for x, y in f.items()}
        require(len(f) == len(inv) == len(task["objects"]), "not a bijection")
        key = (frozenset((inv[x], t) for x, t in key[0]),
               *(frozenset((p, tuple(inv[x] for x in xs), n) for p, xs, n in group)
                 for group in key[1:]))
    else:
        f = {x: x for x in task["objects"]}
    proof = rev._cache[key]
    world = Reference.capture(rev._source, task).interpreter()
    meter = Meter(200000)
    lifted = translated(proof, f)
    require(check_certificate(world, proof.version, lifted, meter), "invalid translation")
    return meter.spent, len(lifted.states), len(lifted.rules)


def audit_stream(data, *, prior=False):
    """A separate cold rebuild, exact-only control, and known eligibility schedule."""
    cold, exact, planner = VersionedPlanner("flush"), VersionedPlanner("keep"), TransferPlanner()
    classes = {}
    for v, (label, m, tasks) in enumerate(data):
        cold.update(m)
        exact.update(m)
        update = planner.update(m)
        rev = planner._current
        if not prior:
            if v in (0, 4, 5, 6, 7):
                classes.clear()
            require(set(classes) == set(rev._cache), (v, "unexpected retained keys"))
        else:
            # In the old all-renamed case all lanes present in a retained
            # certificate must be exactly those allowed by the edit schedule.
            dirty = {"supply": {0}, "relax": {1}, "shortcut": {2}, "retarget": {3},
                     "new_dependency": {4}, "supply_dependency": {4}}
            if label in ("narrow", "restore", "redirect", "reset_alias"):
                classes.clear()
            symbols = {"display" if i == 0 else f"done_{i}" for i in dirty.get(label, ())}
            classes = {k: val for k, val in classes.items() if not any(p in symbols for p, _, _ in k[2])}
            require(set(classes) == set(rev._cache), (label, "prior eligibility mismatch"))
        for i, task in enumerate(tasks):
            key = raw(task)
            code = exhaustive(key, m.D_t)
            eligible = code in classes.values()
            a, b, c = [p.plan(task, max_depth=DEPTH) for p in (cold, exact, planner)]
            compare(task, a, b)
            compare(task, a, c)
            oracle = _oracle(m, task, a)
            require(not c.cache_hit or (eligible and c.proof_status == "reused"), "false reuse")
            require(not c.transfer_map or c.cache_hit, "unused correspondence")
            extra, states, rules = shadow(rev, task, c) if c.cache_hit else (0, 0, 0)
            if c.proof_status == "certified":
                classes[key] = code
            require(set(classes) == set(rev._cache), "unjustified store")
            yield dict(v=v, edit=label, job=i, status=c.result.status, steps=len(c.result.plan),
                       possible=int(eligible), exact=int(bool(b.cache_hit)), hit=c.cache_hit,
                       moved=int(bool(c.transfer_map)), proposals=c.proposals, cap=c.match_limit,
                       oracle=oracle, rechecked=extra, states=states, rules=rules,
                       checks=c.build_checks + c.proof_checks + c.dfs_checks,
                       dropped=update.dropped if i == 0 else 0)


def audit_graphs():
    # Independent pair oracle: the source a and target d are distinguished.
    # The only remaining permutation besides identity exchanges b and c.
    swap = {"a": "a", "b": "c", "c": "b", "d": "d"}
    planner = TransferPlanner()
    buckets = defaultdict(list)
    counts = Counter()
    seen = set()
    for m, task in graphs():
        if not counts["tasks"]:
            planner.update(m)
        key = raw(task)
        edges = frozenset(xs for p, xs, _ in key[1] if p == "link")
        other = frozenset((swap[x], swap[y]) for x, y in edges)
        label = min(tuple(sorted(edges)), tuple(sorted(other)))
        signature, parts = partition(key)
        buckets[signature].append((key, parts, label, task["expected_status"]))
        obs = planner.plan(task, max_depth=DEPTH)
        check(task, obs)
        _oracle(m, task, obs)
        counts["tasks"] += 1
        counts[obs.result.status] += 1
        if obs.result.status == "unsolvable":
            counts["opportunities"] += int(label in seen)
            require(not obs.cache_hit or label in seen, "wrong graph reuse")
            if obs.cache_hit:
                shadow(planner._current, task, obs)
                counts["rechecked"] += 1
            seen.add(label)
    counts["negative_classes"] = len(seen)
    counts["buckets"] = len(buckets)
    counts["classes"] = len({x[2] for group in buckets.values() for x in group})
    # Test directly even if BFS found a plan, including every unordered
    # distinct pair passing the coarse filter. Cross-bucket true pairs checked below.
    for group in buckets.values():
        for i, (key, parts, label, answer) in enumerate(group):
            for right, target, other, outcome in group[:i]:
                found = any(equivalent(key, right, f, {}) for f in proposals(parts, target))
                require(found == (label == other), "pair disagrees with exhaustive oracle")
                counts["pairs"] += 1
                counts["isomorphic" if found else "rejected"] += 1
                counts["opposite_answers"] += int(answer != outcome)
    require(counts["isomorphic"] == counts["tasks"] - counts["classes"], "lost graph pairs")
    return dict(counts)


def audit_prior():
    original, old = source_model()
    for name, model, tasks in (("old", original, old), ("heldout", original, heldout()),
                               ("switch", switches(), worlds())):
        baseline = LocalSession(model, "indexed")
        planner = TransferPlanner()
        planner.update(model)
        stats = Counter()
        for task in tasks:
            base, candidate = baseline.plan(task, max_depth=DEPTH), planner.plan(task, max_depth=DEPTH)
            compare(task, base, candidate)
            stats["tasks"] += 1
            stats[candidate.result.status] += 1
            stats["hits"] += int(bool(candidate.cache_hit))
            if candidate.cache_hit:
                shadow(planner._current, task, candidate)
        yield dict(group=name, **stats)


def audit(out):
    _write(out / "regression.csv", list(audit_prior()))
    _write(out / "graphs.csv", [audit_graphs()])
    print("regression and graphs checked", flush=True)
    prior = [dict(width=w, **row) for w in (0, 5)
             for row in audit_stream(renamed_prior(w), prior=True)]
    _write(out / "prior.csv", prior)
    print("earlier all-renamed control checked", flush=True)
    results = []
    for seed in SEEDS:
        for family, mode in product(FAMILIES, MODES):
            rows = list(audit_stream(stream(family, mode, seed)))
            if seed == SEEDS[0]:
                results.extend(dict(family=family, mode=mode, **r) for r in rows)
            yield dict(seed=seed, family=family, mode=mode, tasks=len(rows),
                       negatives=sum(r["status"] == "unsolvable" for r in rows),
                       possible=sum(r["possible"] for r in rows), exact=sum(r["exact"] for r in rows),
                       hits=sum(bool(r["hit"]) for r in rows), moved=sum(r["moved"] for r in rows),
                       caps=sum(bool(r["cap"]) for r in rows), max_source=max(r["oracle"] for r in rows),
                       rechecked=sum(r["rechecked"] for r in rows), checks=sum(r["checks"] for r in rows))
        print("audited", seed, flush=True)
    _write(out / "examples.csv", results)
