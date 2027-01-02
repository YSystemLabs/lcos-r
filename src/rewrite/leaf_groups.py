"""Planner view of active starts with one structural successor.

Group membership depends only on input. A leaf decision depends on the endpoint's
outgoing column and goal membership, never on the continued existence of its parents.
"""
from collections import defaultdict


class LeafGroups:
    def __init__(self, pattern, cache):
        self.edge, self.src, self.dst = pattern
        self.cache = cache
        self.previous_targets = set()
        self.by_end = defaultdict(set)
        self.end_of = {}
        self.other = set()
        self.pending = set()
        self.live = set()
        self.reads = 0

    def sync(self, index, affected, changes, targets):
        self.reads = 0
        for atom in affected:
            end = None
            if atom in index.starts:
                rows = index.columns.get((self.edge, self.src, atom[1][0]), ())
                self.reads += 1
                if len(rows) == 1:
                    end = next(iter(rows))[self.dst]
            old = self.end_of.get(atom)
            if end is not None and old == end:
                continue
            self.other.discard(atom)
            if old is not None:
                del self.end_of[atom]
                bucket = self.by_end[old]
                bucket.remove(atom)
                if not bucket:
                    del self.by_end[old]
                    self.live.discard(old)
                    self.pending.discard(old)
            if end is not None:
                if end not in self.by_end:
                    self.pending.add(end)
                self.by_end[end].add(atom)
                self.end_of[atom] = end
            elif atom in index.starts:
                self.other.add(atom)

        # A newly opened edge need not start at a seed. Track it independently.
        changed = self.previous_targets ^ targets
        self.previous_targets = targets
        if changes is not None:
            changed.update(p.args[self.src] for p in (*changes.add, *changes.remove)
                           if p.name == self.edge)
        self.pending.update(y for y in changed if y in self.by_end)

    def classify(self, forward, obs):
        """Only commit complete one-key decisions, even if propagation later stops."""
        if not self.cache:
            self.pending = set(self.by_end)
        obs.group_hits += len(self.by_end) - len(self.pending)
        while self.pending:
            forward.charge()
            obs.group_checks += 1
            y = self.pending.pop()
            if y in self.previous_targets or (self.edge, self.src, y) in forward.index.columns:
                self.live.add(y)
            else:
                self.live.discard(y)
        if len(self.by_end) > len(self.live):
            forward.omitted = True
        # Each passed-through singleton origin still pays a seed visit.
        passed = 0
        for y in self.live:
            for atom in self.by_end[y]:
                forward.charge()
                passed += 1
                forward._record(atom)
        obs.terminal_skips += len(self.end_of) - passed
        for atom in self.other:
            forward.charge()
            if not forward._terminal(atom, obs):
                forward._record(atom)
