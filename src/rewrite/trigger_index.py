"""Compiled planner-side necessary conditions for starting a relaxed derivation."""
from collections import defaultdict

from src.rewrite.early import _extend, _ground


def terminal_pattern(actions, writes):
    """Recognize a single monotone unary transfer with a necessary binary edge."""
    if len(actions) != 1:
        return None
    _, yes, no, add, delete = next(iter(actions.values()))
    if len(add) != 1 or delete or len(add[0][1]) != 1:
        return None
    pred, (dst,) = add[0]
    origins = [xs for p, xs in yes if p == pred]
    if len(origins) != 1 or len(origins[0]) != 1 or any(p == pred for p, _ in no):
        return None
    src, = origins[0]
    for p, xs in yes:
        if p not in writes and src != dst and len(xs) == 2 and set(xs) == {src, dst}:
            return p, xs.index(src), xs.index(dst)
    return None


class PlannerTriggers:
    """Index only conditions whose edited row identifies an entire seed tuple."""

    def __init__(self, actions, writes, growing):
        self.growing = growing
        self.tests = defaultdict(list)
        self.affected = defaultdict(set)
        for params, yes, no, add, _ in actions.values():
            if not add:
                continue
            for pred, variables in yes:
                if pred not in growing:
                    continue
                args = set(variables)
                anchors = [(p, xs) for p, xs in yes if p not in writes and args.issubset(xs)]
                # A one-column bucket cannot localize a multi-variable key:
                # unrelated tuples in it can change the overflow decision.
                if len(args) > 1:
                    anchors = [(p, xs) for p, xs in anchors if set(xs) == args]
                # A consumer without a usable static anchor forces conservative retention.
                if not anchors:
                    self.tests[pred].append(None)
                    continue
                relation, fields = max(anchors, key=lambda t: len(set(t[1])))
                bound = set(fields)
                positive = [(p, xs) for p, xs in anchors if set(xs) <= bound]
                negative = [(p, xs) for p, xs in no
                            if p not in writes and args <= set(xs) <= bound]
                for p, xs in positive + negative:
                    self.affected[p].add((pred, tuple(xs.index(x) for x in variables)))
                # A full key has at most one row. Otherwise, route bucket changes
                # through exactly the same first occurrence used by affected[].
                column = fields.index(variables[0]) if variables and args != bound else None
                self.tests[pred].append((params, variables, relation, fields, column,
                                         args == bound, positive, negative))

    def _enabled(self, index, seed):
        pred, values = seed
        for test in self.tests.get(pred, ()):
            if test is None:
                return True
            params, variables, relation, fields, column, direct, yes, no = test
            env = _extend({}, variables, values, params, index.types)
            if env is None:
                continue
            if direct:
                self.probes += 1
                if _ground(yes, env) <= index.initial and _ground(no, env).isdisjoint(index.initial):
                    return True
                continue
            rows = (index.rows[relation] if column is None else
                    index.columns.get((relation, column, values[0]), ()))
            # Unexamined rows could be witnesses. Never use a prefix to rule them out.
            if len(rows) > 16:
                self.overflow += 1
                return True
            for row in rows:
                self.probes += 1
                full = _extend(env, fields, row, params, index.types)
                if (full is not None and _ground(yes, full) <= index.initial
                        and _ground(no, full).isdisjoint(index.initial)):
                    return True
        return False

    def update(self, index, route, change, rescan):
        self.probes = self.overflow = self.reviewed = 0
        if route == "repeat":
            return
        if rescan or route != "delta":
            index.starts = set()
            todo = index.seeds
        else:
            todo = set()
            for term in (*change.add, *change.remove):
                xs = term.args
                if term.name in self.growing:
                    todo.add((term.name, tuple(xs)))
                for pred, columns in self.affected.get(term.name, ()):
                    fact = pred, tuple(xs[i] for i in columns)
                    if fact in index.seeds:
                        todo.add(fact)
        self.reviewed = len(todo)
        for seed in todo:
            if seed in index.seeds and self._enabled(index, seed):
                index.starts.add(seed)
            else:
                index.starts.discard(seed)
        return todo
