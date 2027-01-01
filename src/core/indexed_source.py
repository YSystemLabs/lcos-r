"""Source-side access to a checked revision. No planner representation or move index."""
from collections import defaultdict
from copy import copy
from itertools import product

from src.core.reference import Interpreter
from src.core.support import SourceSupport
from src.core.validation import base_name


# A change to one of these symbols can affect other initial facts or a state invariant.
STATE_ROLES = frozenset(("holding", "hand_free", "reachable", "on", "in", "open", "closed",
                         "empty", "full", "dirty", "clean"))


class IndexedSource(SourceSupport):
    """Use one required static source relation as a necessary condition per writer.

    All remaining typed parameters and all original guards are checked by the source
    extractor. In particular, never treat a missing dynamic fact as a blocker.
    """

    def __init__(self, source):
        super().__init__(source)
        self.anchors = {}
        for writers in self._writers.values():
            for action, _, conditions in writers:
                self.anchors[action.name] = tuple(
                    (base_name(source, p.name), tuple(p.args)) for p in conditions
                    if not p.negated and base_name(source, p.name) not in self._writers)
        self.relations = {name for terms in self.anchors.values() for name, _ in terms}

    def _bindings(self, world, action, pattern, values, meter):
        anchors = self.anchors[action.name]
        if not anchors:
            yield from super()._bindings(world, action, pattern, values, meter)
            return
        effect = {}
        for x, v in zip(pattern, values, strict=True):
            if effect.setdefault(x, v) != v:
                return
        # Any necessary positive static atom suffices. Prefer a small posting.
        best = None
        for name, variables in anchors:
            rows = world.postings.get((name, None, None), ())
            for i, x in enumerate(variables):
                if x in effect:
                    bucket = world.postings.get((name, i, effect[x]), ())
                    if len(bucket) < len(rows):
                        rows = bucket
            if best is None or len(rows) < len(best[0]):
                best = rows, variables
        rows, variables = best
        for row in rows:
            meter.charge()  # Even failed partial matches consume verification budget.
            env = effect.copy()
            if any(env.setdefault(x, v) != v for x, v in zip(variables, row, strict=True)):
                continue
            domains = []
            for p in action.parameters:
                choices = world.domains.get(p.type_name, ())
                if p.name in env:
                    if env[p.name] not in choices:
                        break
                    domains.append((env[p.name],))
                else:
                    domains.append(sorted(choices))
            else:
                yield from product(*domains)


class _World(Interpreter):
    """The source owns its initial state and its type domains. Reads are serialized."""

    def __init__(self, sig, task, guards, relations, seed_names=None):
        super().__init__(sig, task, guard_index=guards)
        self.initial = set(self.initial)
        self.relations = relations
        self.seed_names = seed_names
        self.seeds = set() if seed_names is not None else None
        self.postings = defaultdict(set)
        for fact in self.initial:
            self._index(fact, True)

    def _index(self, fact, insert):
        name, args = fact
        if self.seeds is not None and name in self.seed_names:
            if insert:
                self.seeds.add(fact)
            else:
                self.seeds.remove(fact)
        if name not in self.relations:
            return
        for i, value in [(None, None), *enumerate(args)]:
            key = name, i, value
            if insert:
                self.postings[key].add(args)
            else:
                self.postings[key].remove(args)
                if not self.postings[key]:
                    del self.postings[key]

    def update(self, task, add, remove):
        for p in remove:
            fact = self._fact(p, {})
            self.initial.remove(fact)
            self._index(fact, False)
        for p in add:
            fact = self._fact(p, {})
            self.initial.add(fact)
            self._index(fact, True)
        self.task = task


class SourceReference:
    """Negative proofs use the independent complete state. Positive replay reads source atoms."""

    def __init__(self, sig, task, guards, support):
        self.world = _World(sig, task, guards, support.relations, getattr(support, "seed_names", None))
        self.full_replay = bool(STATE_ROLES.intersection(sig.predicate_names()))

    def interpreter(self):
        return self.world

    def for_plan(self, plan):
        if self.full_replay:
            return self
        return _ReplayReference(self.world, plan)


class _ReplayReference:
    """Used only by verify_result, which consumes the verdict, never a successor state."""

    def __init__(self, world, plan):
        self.world, self.plan = world, plan

    def interpreter(self):
        w = self.world
        needed = {w._fact(p, {}) for p in w.task["goal"]}
        for i, text in enumerate(self.plan, 1):
            action, env = w._decode(i, text)
            terms = action.preconditions + action.effects
            for guard in w._guard_index.get(action.name, ()):
                terms = terms + guard.requires
            needed.update(w._fact(p, env) for p in terms)
        view = copy(w)
        view.initial = frozenset(w.initial.intersection(needed))
        return view
