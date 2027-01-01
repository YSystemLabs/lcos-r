"""A source-side backward closure for negative verification, independent of search."""
from collections import defaultdict
from dataclasses import dataclass
from itertools import product

from src.core.local_proof import Inconclusive, Rule
from src.core.renaming import equivalent
from src.core.validation import base_name


@dataclass(frozen=True)
class Scope:
    objects: frozenset
    initial: frozenset
    positive: frozenset
    negative: frozenset
    facts: frozenset
    rules: frozenset

    def key(self):
        # Different namespaces for facts and action occurrences. Include the
        # truth value of *every* tracked fact, not only initially true atoms.
        labels = {("fact_" + n, args, (n, args) not in self.initial) for n, args in self.facts}
        labels.update(("rule_" + r.name, r.args, False) for r in self.rules)
        goals = frozenset((n, args, sign) for sign, group in ((False, self.positive),
                                                            (True, self.negative)) for n, args in group)
        return self.objects, frozenset(labels), goals


@dataclass(frozen=True)
class Evidence:
    version: object
    scope: Scope
    states: frozenset


class SourceSupport:
    """Compile possible writers from all source effects, without the search index."""

    def __init__(self, source):
        writers = defaultdict(list)
        for a in source.A_t.values():
            conditions = list(a.preconditions)
            for guard in source.C_t.values():
                if a.name in guard.actions:
                    conditions.extend(guard.requires)
            for effect in a.effects:
                name = base_name(source, effect.name)
                writers[name].append((a, tuple(effect.args), conditions))
        self._writers = dict(writers)
        self._source = source

    def _bindings(self, world, action, pattern, values, meter):
        # Only parameters fixed by the effect can be restricted here. Include
        # every legal value for the rest, including parameters absent in effects.
        env = {}
        for var, val in zip(pattern, values, strict=True):
            if env.setdefault(var, val) != val:
                return
        domains = []
        for param in action.parameters:
            choices = world.domains.get(param.type_name, ())
            if param.name in env:
                if env[param.name] not in choices:
                    return
                domains.append((env[param.name],))
            else:
                domains.append(sorted(choices))
        yield from product(*domains)

    def extract(self, world, meter, *, possible=None):
        if self._source is not world.sig:
            raise Inconclusive("source_mismatch")
        yes, no = set(), set()
        for literal in world.task["goal"]:
            (no if literal.negated else yes).add(world._fact(literal, {}))
        todo = list(yes | no)
        visited, facts, rules = set(), set(), []
        while todo:
            fact = todo.pop()
            if fact in facts:
                continue
            facts.add(fact)
            for a, pattern, conditions in self._writers.get(fact[0], ()):
                for args in self._bindings(world, a, pattern, fact[1], meter):
                    meter.charge()
                    if (a.name, args) in visited:
                        continue
                    visited.add((a.name, args))
                    env = {p.name: x for p, x in zip(a.parameters, args)}
                    pos, neg = set(), set()
                    for p in conditions:
                        atom = world._fact(p, env)
                        # An initially false condition is a permanent blocker
                        # only if its normalized predicate has NO writer.
                        if atom[0] not in self._writers and (atom in world.initial) == p.negated:
                            break
                        (neg if p.negated else pos).add(atom)
                    else:
                        if possible is not None and not all(map(possible, pos)):
                            continue
                        add, delete = set(), set()
                        for p in a.effects:
                            (delete if p.negated else add).add(world._fact(p, env))
                        todo.extend((pos | neg) - facts)
                        rules.append(Rule(a.name, args, frozenset(pos), frozenset(neg),
                                          frozenset(add), frozenset(delete)))
        # Restrict effects only AFTER the fixed point. A later dependency can
        # expose a second effect of a binding that was already visited.
        projected = frozenset(r._replace(add=r.add & facts, delete=r.delete & facts) for r in rules)
        names = {x for _, args in facts for x in args}
        names.update(x for r in rules for x in r.args)
        return Scope(frozenset((x, world.task["objects"][x]) for x in names),
                     frozenset(world.initial & facts), frozenset(yes), frozenset(no), frozenset(facts), projected)


def prove(scope, version, meter):
    """Exhaust projected source transitions, allowing extra invariant-violating states."""
    seen, stack = {scope.initial}, [scope.initial]
    while stack:
        state = stack.pop()
        if scope.positive <= state and state.isdisjoint(scope.negative):
            raise Inconclusive("projected_goal")
        for r in scope.rules:
            meter.charge()
            if r.yes <= state and state.isdisjoint(r.no):
                nxt = (state - r.delete) | r.add
                if nxt not in seen:
                    stack.append(nxt)
                    seen.add(nxt)
    return Evidence(version, scope, frozenset(seen))


def corresponding(old, new, mapping, constants):
    """Check the proposed correspondence independently of the candidate filter."""
    if not equivalent(old.key(), new.key(), mapping, constants):
        return False

    def image(facts):
        return frozenset((name, tuple(mapping[x] for x in xs)) for name, xs in facts)

    # A matching name and argument list alone never authorizes an old rule.
    return frozenset(Rule(r.name, tuple(mapping[x] for x in r.args), image(r.yes), image(r.no),
                          image(r.add), image(r.delete)) for r in old.rules) == new.rules
