"""P1.5 experiments: immutable version scope, signed writer index, optional grounding slice."""
from collections import defaultdict
from copy import deepcopy
from types import MappingProxyType

from src.core.pddl_generator import _complements, _problem_text
from src.core.reference import Interpreter
from src.core.search import parse_problem
from src.core.validation import check_task, require
from src.rewrite.pass3_object_pruning import InvalidSlice
from src.rewrite.planner import PlannerSession


STRATEGIES = ("p1", "snapshot", "indexed", "always", "auto")


def _symbols(positive, negative):
    return tuple((sign, name) for sign, terms in ((True, positive), (False, negative))
                 for name, _ in terms)


class _WriterIndex:
    """Derived from the checked PDDL exactly once per model, never from task labels."""

    def __init__(self, actions):
        dependencies = {}
        writers = defaultdict(list)
        for name, (_, pos, neg, add, delete) in actions.items():
            dependencies[name] = _symbols(pos, neg)
            for output in set(_symbols(add, delete)):
                writers[output].append(name)
        self._pre = MappingProxyType(dependencies)
        self._writers = MappingProxyType({k: tuple(v) for k, v in writers.items()})
        # Check source coverage separately at construction, not with a model scan per query.
        for name, row in actions.items():
            for sign, effects in ((True, row[3]), (False, row[4])):
                for symbol, _ in effects:
                    require(name in self._writers[sign, symbol], "incomplete signed index")

    def revised(self, before, after):
        """Patch a trusted immutable index using the two parsed domains."""
        changed = {n for n in before.keys() | after.keys() if before.get(n) != after.get(n)}
        if not changed:
            return self
        dependencies = dict(self._pre)
        writers = dict(self._writers)
        affected = {}
        for name in sorted(changed):
            if name in before:
                del dependencies[name]
                for output in set(_symbols(*before[name][3:5])):
                    affected.setdefault(output, set(writers[output])).remove(name)
            if name in after:
                dependencies[name] = _symbols(*after[name][1:3])
                for output in set(_symbols(*after[name][3:5])):
                    affected.setdefault(output, set(writers.get(output, ()))).add(name)
        for symbol, names in affected.items():
            if names:
                writers[symbol] = tuple(sorted(names))
            else:
                del writers[symbol]
        index = object.__new__(_WriterIndex)
        index._writers = MappingProxyType(writers)
        index._pre = MappingProxyType(dependencies)
        return index

    def select(self, actions, choices, goals, forbidden, obs):
        needed = _symbols(goals, forbidden)
        todo, seen, chosen, viability = list(needed), set(), set(), {}

        def eligible(name):
            if name not in viability:
                viability[name] = all(choices.get(t) for t in actions[name][0].values())
            return viability[name]

        while todo:
            symbol = todo.pop()
            if symbol in seen:
                continue
            seen.add(symbol)
            for name in self._writers.get(symbol, ()):
                if name not in chosen and eligible(name):
                    chosen.add(name)
                    todo.extend(self._pre[name])
        # Read requirements again from retained actions, including all original guards.
        proof = set(needed)
        for name in chosen:
            proof.update(_symbols(*actions[name][1:3]))
        for symbol in proof:
            if any(name not in chosen and eligible(name)
                   for name in self._writers.get(symbol, ())):
                raise InvalidSlice("missing writer in indexed demand")
        obs.schemas_visited += len(viability)
        return {name: actions[name] for name in sorted(chosen)}


class _TaskReference:
    """Use the private source copy, not the searcher's derived writer index."""

    def __init__(self, sig, task, guards):
        self._sig, self._task, self._guards = sig, task, guards

    def cache_key(self):
        def literals(group):
            return frozenset((p.name, tuple(p.args), p.negated) for p in self._task[group])
        return frozenset(self._task["objects"].items()), literals("init"), literals("goal")

    def interpreter(self):
        return Interpreter(self._sig, self._task, guard_index=self._guards)


def choose_slice(moves, initial, goal, forbidden):
    """Fixed P1.5 rule. All inputs are observable before BFS."""
    missing = len(goal - initial) + len(forbidden & initial)
    if not missing or len(moves) < 12 or (missing < 2 and len(moves) < 48):
        return False
    for _, _, pos, neg, add, delete in moves:
        if pos <= initial and neg.isdisjoint(initial):
            after = (initial - delete) | add
            if goal <= after and forbidden.isdisjoint(after):
                return False
    return True


class LocalSession(PlannerSession):
    """Construct a new session for each model revision. Never store solved plans."""

    def __init__(self, source, strategy):
        require(strategy in STRATEGIES, f"unknown strategy: {strategy}")
        # The parent freezes a private source and validates it during domain export.
        super().__init__(source, "demand")
        self._strategy = strategy
        self._index = None
        if strategy != "p1":
            self._complements = _complements(self._source)
            guards = defaultdict(list)
            for constraint in self._source.C_t.values():
                for name in constraint.actions:
                    guards[name].append(constraint)
            self._guards = MappingProxyType({k: tuple(v) for k, v in guards.items()})
        if strategy in ("indexed", "always", "auto"):
            self._index = self._make_index()

    def _make_index(self):
        return _WriterIndex(self._parsed[3])

    def _prepare(self, task):
        if self._strategy == "p1":
            return super()._prepare(task)
        # Only the validated version is reused. Facts, goals and object types change per call.
        t = deepcopy({key: task[key] for key in ("name", "objects", "init", "goal")})
        facts = set(check_task(self._source, t))
        ref = _TaskReference(self._source, t, self._guards)
        text = _problem_text(self._model, t["name"], "lcos-r", t["objects"],
                             facts, t["goal"], self._complements)
        return ref, parse_problem(text, *self._parsed[:3])

    def _choose(self, mode, objects, goal, forbidden, obs):
        targets = {x for _, args in goal | forbidden for x in args}
        ordered = {n: objects[n] for n in sorted(objects, key=lambda x: (x not in targets, x))}
        if mode == "mapping" or self._index is None:
            return super()._choose(mode, ordered, goal, forbidden, obs)
        _, types, _, actions = self._parsed
        choices = defaultdict(list)
        for name, typ in ordered.items():
            for t in types[typ]:
                choices[t].append(name)
        return choices, self._index.select(actions, choices, goal, forbidden, obs)

    def _use_slice(self, mode, moves, initial, goal, forbidden):
        if mode == "mapping":
            return False
        if self._strategy == "auto":
            return choose_slice(moves, initial, goal, forbidden)
        return self._strategy == "always"
