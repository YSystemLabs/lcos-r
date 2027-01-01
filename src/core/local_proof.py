"""Inductive non-reachability certificates, checked against the original model.

No PDDL, planner transition, selection index or proof builder is used here.
The checker admits an over-approximation of legal executions. Ignoring source
invariants can make a proof fail, but cannot remove a legal trajectory.
"""
from dataclasses import dataclass
from itertools import product
from typing import NamedTuple


class Inconclusive(ValueError):
    """The local argument failed. The only remaining authority is the full DFS."""


@dataclass
class Meter:
    limit: int
    spent: int = 0

    def charge(self):
        if self.spent >= self.limit:
            raise Inconclusive("proof_budget")
        self.spent += 1


class Rule(NamedTuple):
    name: str
    args: tuple
    yes: frozenset
    no: frozenset
    add: frozenset
    delete: frozenset


@dataclass(frozen=True)
class Certificate:
    # Session-scoped, not serialized. Identity is checked in addition to semantics.
    version: object
    objects: frozenset
    initial: frozenset
    positive: frozenset
    negative: frozenset
    facts: frozenset
    rules: frozenset
    states: frozenset


def _require(ok, reason):
    if not ok:
        raise Inconclusive(reason)


def _source_rules(world, facts, meter):
    # Enumerate every well-typed source binding, even if the search classified
    # it as statically dead. Omission is allowed only for a projected self-loop.
    for a in world.sig.A_t.values():
        args = [p.name for p in a.parameters]
        choices = [sorted(world.domains[p.type_name]) for p in a.parameters]
        conditions = list(a.preconditions)
        for guard in world.sig.C_t.values():
            if a.name in guard.actions:
                conditions.extend(guard.requires)
        for values in product(*choices):
            meter.charge()
            env = dict(zip(args, values))
            add, delete = set(), set()
            for p in a.effects:
                (delete if p.negated else add).add(world._fact(p, env))
            if facts is not None and facts.isdisjoint(add) and facts.isdisjoint(delete):
                continue
            yes, no = set(), set()
            for p in conditions:
                (no if p.negated else yes).add(world._fact(p, env))
            if facts is not None:
                _require(yes <= facts and no <= facts, "missing_dependency")
            yield Rule(a.name, values, frozenset(yes), frozenset(no),
                       frozenset(add), frozenset(delete))


def check_certificate(world, version, proof, meter):
    """Accept only if the projected initial state is in a closed goal-free set."""
    _require(type(proof) is Certificate and proof.version is version, "wrong_version")
    _require(all(type(x) is frozenset for x in (
        proof.objects, proof.initial, proof.positive, proof.negative,
        proof.facts, proof.rules, proof.states)), "bad_schema")
    _require(proof.objects == frozenset(world.task["objects"].items()), "wrong_objects")
    _require(proof.initial == world.initial, "wrong_initial")
    yes, no = set(), set()
    for literal in world.task["goal"]:
        (no if literal.negated else yes).add(world._fact(literal, {}))
    _require(yes == proof.positive and no == proof.negative, "wrong_goal")
    facts = proof.facts
    _require(yes <= facts and no <= facts, "missing_goal")
    _require((world.initial & facts) in proof.states, "missing_start")

    # Rebuild from source and compare in both directions. Use only reconstructed
    # operations for the induction step, never transitions supplied by a producer.
    rules = tuple(_source_rules(world, facts, meter))
    _require(frozenset(rules) == proof.rules, "wrong_bindings")
    needed = yes | no
    for r in rules:
        needed.update(r.yes, r.no)
    _require(facts == needed, "wrong_projection")
    for state in proof.states:
        _require(type(state) is frozenset and state <= facts, "bad_state")
        _require(not (yes <= state and no.isdisjoint(state)), "contains_goal")
        for r in rules:
            meter.charge()
            if r.yes <= state and state.isdisjoint(r.no):
                # Source deletes first, then adds. Invariant violations are
                # intentionally allowed here, so all legal steps are covered.
                after = set(state)
                after.difference_update(r.delete)
                after.update(r.add)
                after.intersection_update(facts)
                _require(frozenset(after) in proof.states, "missing_successor")
    return True
