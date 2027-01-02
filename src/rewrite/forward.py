"""Positive relaxed reachability from checked planning schemas, with witness invalidation."""
from collections import defaultdict, deque
from time import perf_counter

from src.rewrite.early import _extend, _ground
from src.rewrite.incremental import _Rows


class _Limit(Exception):
    pass


class _ForwardRows(_Rows):
    def _probe(self):
        self.obs.charge()


class Forward:
    """Maintain one finite derivation per reachable addable atom, never a cycle of counts."""

    def __init__(self, actions, writes, limit, incremental):
        self.actions = actions
        self.growing = {p for row in actions.values() for p, _ in row[3]}
        self.fixed_no = {}
        self.start = []
        self.trigger = defaultdict(list)
        self.producer = defaultdict(list)
        self.limit = limit
        self.incremental = incremental
        self.pattern = None
        for name, (_, pos, neg, add, _) in actions.items():
            if not add:
                continue
            self.fixed_no[name] = [(p, xs) for p, xs in neg if p not in writes]
            if not any(p in self.growing for p, _ in pos):
                self.start.append(name)
            for p, xs in pos:
                self.trigger[True, p].append((name, xs))
            for p, xs in self.fixed_no[name]:
                self.trigger[False, p].append((name, xs))
            for p, xs in add:
                self.producer[p].append((name, xs))
        self.reset()

    def reset(self):
        self.version = None
        self.omitted = False
        self.parents = {}
        self.children = defaultdict(set)
        self.queue = deque()
        self.index = self.rows = None

    def charge(self):
        if self.work >= self.limit:
            raise _Limit
        self.work += 1
        if perf_counter() >= self.deadline:
            raise TimeoutError

    def possible(self, atom):
        # A skipped start is still true. It can satisfy the goal, a delete-only
        # consumer, or a newly enabled binding triggered by a different premise.
        if hasattr(self.index, "starts") and atom in self.index.initial:
            return True
        return atom in (self.parents if atom[0] in self.growing else self.index.initial)

    def _record(self, fact, dependencies=()):
        if fact in self.parents:
            return
        self.parents[fact] = dependencies
        for literal in dependencies:
            self.children[literal].add(fact)
        self.queue.append(fact)

    def _fire(self, name, variables=(), values=()):
        self.charge()
        params, pos, _, add, _ = self.actions[name]
        idx = self.index
        fixed = _extend({}, variables, values, params, idx.types)
        if fixed is None:
            return
        for args in self.rows.bindings(idx.static[name], params, fixed, idx.types, idx.choices):
            self.charge()
            env = dict(zip(params, args, strict=True))
            yes = _ground(pos, env)
            if not all(map(self.possible, yes)):
                continue
            no = _ground(self.fixed_no[name], env)
            if not no.isdisjoint(idx.initial):
                continue
            # Every growing parent is already established. Effects are unconditional.
            dependencies = tuple((True, f) for f in yes) + tuple((False, f) for f in no)
            for atom in _ground(add, env):
                self._record(atom, dependencies)

    def _trigger(self, sign, atom):
        p, args = atom
        for name, variables in self.trigger.get((sign, p), ()):
            self._fire(name, variables, args)

    def _terminal(self, atom, obs):
        relation, src, dst = self.pattern
        columns = self.index.columns
        for row in columns.get((relation, src, atom[1][0]), ()):
            self.charge()
            obs.terminal_rows += 1
            target = row[dst]
            if (atom[0], (target,)) in self.targets or (relation, src, target) in columns:
                return False
        self.omitted = True
        obs.terminal_skips += 1
        return True

    def _initial(self, obs):
        if hasattr(self.index, "leaves"):
            self.index.leaves.classify(self, obs)
        else:
            seeds = getattr(self.index, "starts", self.index.seeds)
            for atom in self.index.initial if seeds is None else seeds:
                self.charge()
                if atom[0] in self.growing and (self.pattern is None or not self._terminal(atom, obs)):
                    self._record(atom)
        for name in self.start:
            self._fire(name)

    def _invalidate(self, add, remove):
        """Remove affected witnesses completely before admitting alternative derivations."""
        pending = list(remove)
        for atom in add:
            pending.extend(self.children.get((False, atom), ()))
        dirty = []
        while pending:
            self.charge()
            atom = pending.pop()
            pending.extend(self.children.pop((True, atom), ()))
            dependencies = self.parents.pop(atom, None)
            if dependencies is None:
                continue
            dirty.append(atom)
            for lit in dependencies:
                dependents = self.children.get(lit)
                if dependents is not None:
                    dependents.discard(atom)
                    if not dependents:
                        del self.children[lit]
        return dirty

    def _patch(self, change):
        add, remove = [tuple((p.name, tuple(p.args)) for p in group)
                       for group in (change.add, change.remove)]
        dirty = self._invalidate(add, remove)
        for atom in dirty:
            if atom in self.index.initial:
                self._record(atom)
        for atom in add:
            self.charge()
            if atom[0] in self.growing:
                if not hasattr(self.index, "starts") or atom in self.index.starts:
                    self._record(atom)
            else:
                self._trigger(True, atom)
        for atom in remove:
            self._trigger(False, atom)
        # A surviving proof outside the removed region can still support it.
        for atom in dirty:
            if atom not in self.parents:
                for name, pattern in self.producer.get(atom[0], ()):
                    self._fire(name, pattern, atom[1])
        return len(dirty)

    def prepare(self, index, version, change, obs, deadline):
        self.work = 0
        self.deadline = deadline
        reuse = self.incremental and self.version is version
        # A later goal or first outgoing edge can make a skipped leaf relevant.
        patch = self.incremental and change is not None and self.version is change.previous and not self.omitted
        if not (reuse or patch):
            self.reset()
        self.index = index
        self.rows = _ForwardRows(index, self, deadline)
        try:
            if reuse:
                obs.forward_mode = "repeat"
            elif patch:
                obs.forward_mode = "delta"
                obs.forward_removed = self._patch(change)
            else:
                obs.forward_mode = "rebuild"
                self._initial(obs)
            while self.queue:
                self.charge()
                self._trigger(True, self.queue.popleft())
            self.version = version
            obs.forward_facts = len(self.parents)
            return self.possible
        except _Limit:
            self.reset()
            obs.forward_mode = "bypass"
            return None
        except Exception:
            self.reset()
            raise
        finally:
            self.rows = None
            obs.forward_checks = self.work
