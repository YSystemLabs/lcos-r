"""Independent source grouping, derived solely from original predicates and postings."""
from collections import defaultdict


class SourceLeaves:
    def __init__(self, pattern, reuse):
        self.symbol, self.edge, self.column = pattern
        self.reuse = reuse
        self.inputs = {}  # start fact -> unique endpoint, or None for the ordinary path
        self.groups = defaultdict(set)
        self.ordinary = set()
        self.goals = frozenset()
        self.allowed = set()
        self.unchecked = set()
        self.reads = 0

    def sync(self, world, affected, change):
        self.reads = 0
        for fact in affected:
            if fact in self.inputs:
                prev = self.inputs.pop(fact)
                if prev is None:
                    self.ordinary.remove(fact)
                else:
                    self.groups[prev].remove(fact)
                    if not self.groups[prev]:
                        del self.groups[prev]
                        self.allowed.discard(prev)
                        self.unchecked.discard(prev)
            if fact not in world.starts:
                continue
            self.reads += 1
            links = world.postings.get((self.edge, self.column, fact[1][0]), ())
            if len(links) != 1:
                self.inputs[fact] = None
                self.ordinary.add(fact)
            else:
                row, = links
                dest = row[1 - self.column]
                self.inputs[fact] = dest
                if dest not in self.groups:
                    self.unchecked.add(dest)
                self.groups[dest].add(fact)

        current = frozenset(xs[0] for name, xs in (world._fact(p, {}) for p in world.task["goal"])
                            if name == self.symbol)
        self.unchecked.update(y for y in current ^ self.goals if y in self.groups)
        self.goals = current
        if change is not None:
            for literal in change.remove + change.add:
                name, args = world._fact(literal, {})
                if name == self.edge and args[self.column] in self.groups:
                    self.unchecked.add(args[self.column])

    def origins(self, world, work, support, obs):
        if not self.reuse:
            self.unchecked.update(self.groups)
        obs.source_group_hits += len(self.groups) - len(self.unchecked)
        while self.unchecked:
            work.charge()
            obs.source_group_checks += 1
            end = self.unchecked.pop()
            exits = world.postings.get((self.edge, self.column, end))
            if exits or end in self.goals:
                self.allowed.add(end)
            else:
                self.allowed.discard(end)
        support.omitted = len(self.allowed) < len(self.groups)
        skipped = len(self.inputs) - len(self.ordinary)
        for end in self.allowed:
            for start in self.groups[end]:
                work.charge()
                skipped -= 1
                yield start
        obs.source_terminal_skips += skipped
        # Non-singleton origins use the original per-row test.
        for fact in self.ordinary:
            work.charge()
            for row in world.postings.get((self.edge, self.column, fact[1][0]), ()):
                work.charge()
                obs.source_terminal_rows += 1
                dest = row[1 - self.column]
                if dest in self.goals or world.postings.get((self.edge, self.column, dest)):
                    yield fact
                    break
            else:
                support.omitted = True
                obs.source_terminal_skips += 1
