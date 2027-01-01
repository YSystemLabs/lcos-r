"""Single-owner task revisions. Only committed writes can produce a fast delta."""
from copy import deepcopy
from dataclasses import dataclass

from src.core.indexed_source import STATE_ROLES
from src.core.validation import base_name, check_literals, check_task, require


class StaleRevision(ValueError):
    """A read or write must name the current revision of this particular stream."""


@dataclass(frozen=True, eq=False)
class Revision:
    number: int


@dataclass(frozen=True)
class Change:
    previous: Revision
    add: tuple
    remove: tuple


def _key(p):
    return p.name, tuple(p.args), p.negated


class TaskStore:
    """Internal authoritative record. Access under the owning session lock only."""

    def __init__(self, source):
        self.source = source
        self.sequence = 0
        self.head = None
        self.change = None

    def expect(self, token):
        # Equal sequence numbers in two streams convey no authority.
        if self.head is None or token is not self.head:
            raise StaleRevision("missing or stale revision, current snapshot required")

    def _publish(self, change):
        self.sequence += 1
        self.head = Revision(self.sequence)
        self.change = change
        return self.head

    def invalidate(self):
        self.head = self.change = None

    def load(self, task):
        # A failed external resynchronization must not make an old answer look current.
        self.invalidate()
        t = deepcopy({k: task[k] for k in ("name", "objects", "init", "goal")})
        check_task(self.source, t)
        self._install(t)
        return self._publish(None)

    def _install(self, t):
        self.name, self.objects, self.goal = t["name"], t["objects"], t["goal"]
        self.facts = {_key(p): p for p in t["init"]}
        self.simple = all(self._plain(p) for p in self.facts.values())

    def _plain(self, p):
        return not p.negated and p.name == base_name(self.source, p.name)

    def task(self):
        # Internal dictionary view. No client receives a mutable reference to the store.
        return dict(name=self.name, objects=self.objects, init=self.facts.values(), goal=self.goal)

    def apply(self, token, *, add=(), remove=(), goal=None):
        self.expect(token)
        add, remove = deepcopy((tuple(add), tuple(remove)))
        for values in (add, remove):
            check_literals(self.source, values, self.objects)
            require(len({_key(p) for p in values}) == len(values), "duplicate edit")
        require(all(_key(p) in self.facts for p in remove), "removing absent record")
        require(all(_key(p) not in self.facts for p in add), "adding existing record")
        target = self.goal if goal is None else deepcopy(list(goal))
        if goal is not None:
            check_literals(self.source, target, self.objects)
        # Only simple, positive base facts can be changed independently. Aliases,
        # explicit negatives, derived facts and state constraints use full validation.
        fast = self.simple and all(self._plain(p) and p.name not in STATE_ROLES for p in add + remove)
        if not fast:
            records = self.facts.copy()
            for p in remove:
                del records[_key(p)]
            records.update((_key(p), p) for p in add)
            t = dict(self.task(), init=list(records.values()), goal=target)
            check_task(self.source, t)
            self._install(t)
            return self._publish(None)
        # All checks finish before the first write. An edit is the operation itself,
        # never a description of a separate snapshot held by a caller.
        for p in remove:
            del self.facts[_key(p)]
        for p in add:
            self.facts[_key(p)] = p
        self.goal = target
        return self._publish(Change(token, add, remove))
