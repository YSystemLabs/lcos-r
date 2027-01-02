"""Independent source-side start selection. Read only declarations and source records."""
from collections import defaultdict

from src.core.validation import base_name


def source_pattern(support):
    """Check the original action and its guards without consulting compiled terms."""
    sig = support._source
    if len(sig.A_t) != 1:
        return None
    action, = sig.A_t.values()
    if len(action.effects) != 1:
        return None
    effect, = action.effects
    if effect.negated or len(effect.args) != 1:
        return None
    symbol = base_name(sig, effect.name)
    terms = list(action.preconditions)
    for guard in sig.C_t.values():
        if action.name in guard.actions:
            terms.extend(guard.requires)
    dynamic = [p for p in terms if base_name(sig, p.name) == symbol]
    if len(dynamic) != 1 or dynamic[0].negated or len(dynamic[0].args) != 1:
        return None
    before, after = dynamic[0].args[0], effect.args[0]
    if before == after:
        return None
    for p in terms:
        relation = base_name(sig, p.name)
        if not p.negated and relation not in support._writers:
            if tuple(p.args) == (before, after):
                return symbol, relation, 0
            if tuple(p.args) == (after, before):
                return symbol, relation, 1
    return None


class SourceTriggers:
    """A static group can disqualify a start only after checking all compatible rows."""

    def __init__(self, support):
        sig = support._source
        self.adds = support.adds
        self.readers = defaultdict(list)
        self.inverse = defaultdict(set)
        for name, conditions in support.conditions.items():
            static = [(base_name(sig, p.name), tuple(p.args), p.negated)
                      for p in conditions if base_name(sig, p.name) not in support._writers]
            types = {v.name: v.type_name for v in sig.A_t[name].parameters}
            for term in conditions:
                pred = base_name(sig, term.name)
                if term.negated or pred not in self.adds:
                    continue
                slot = tuple(term.args)
                usable = [(q, vs, neg) for q, vs, neg in static if all(x in vs for x in slot)]
                # Multi-column keys need a point lookup. A partial posting would
                # make overflow depend on changes to other keys.
                if len(set(slot)) > 1:
                    usable = [row for row in usable if all(var in slot for var in row[1])]
                # Choose a maximal variable set, and later use the smallest posting
                # among *any* positive relations that bind that entire set.
                bound = max((set(vs) for _, vs, neg in usable if not neg), key=len, default=None)
                if bound is None:
                    self.readers[pred].append(None)
                    continue
                group = [row for row in usable if bound.issuperset(row[1])]
                for q, vs, _ in group:
                    self.inverse[q].add((vs, pred, slot))
                sources = [(q, vs) for q, vs, neg in group if not neg and set(vs) == bound]
                self.readers[pred].append((slot, types, group, sources))

    def _needed(self, w, fact):
        for reader in self.readers.get(fact[0], ()):
            if reader is None:
                return True
            slot, types, terms, sources = reader
            given = dict(zip(slot, fact[1], strict=True))
            if any(given[x] != v for x, v in zip(slot, fact[1], strict=True)):
                continue
            candidates = []
            for name, variables in sources:
                if all(var in given for var in variables):
                    # This one assignment suffices. The full group below checks
                    # membership, repeated variables, types and negative guards.
                    candidates.append(((tuple(given[x] for x in variables),), variables))
                    break
                if not given:
                    candidates.append((w.postings.get((name, None, None), ()), variables))
                for i, x in enumerate(variables):
                    if x in given:
                        candidates.append((w.postings.get((name, i, given[x]), ()), variables))
                        break
            rows, pattern = min(candidates, key=lambda item: len(item[0]))
            if len(rows) > 16:
                self.overflow += 1
                return True
            for row in rows:
                self.probes += 1
                assignment = given.copy()
                for var, val in zip(pattern, row, strict=True):
                    if assignment.setdefault(var, val) != val or val not in w.domains.get(types[var], ()):
                        break
                else:
                    if all(((q, tuple(assignment[x] for x in vs)) in w.initial) != neg
                           for q, vs, neg in terms):
                        return True
        return False

    def _touched(self, w, changes):
        for term in changes:
            name, args = w._fact(term, {})
            if name in self.adds:
                yield name, args
            for pattern, target, variables in self.inverse.get(name, ()):
                # Even a row that fails equality may change the length of the
                # primary posting. Match its first column, then check in _needed.
                env = {}
                for var, val in zip(pattern, args, strict=True):
                    env.setdefault(var, val)
                atom = target, tuple(env[x] for x in variables)
                if atom in w.seeds:
                    yield atom

    def update(self, w, route, change, rescan):
        self.probes = self.overflow = self.reviewed = 0
        if route == "repeat":
            return
        if route == "delta" and not rescan:
            affected = set(self._touched(w, change.remove + change.add))
            w.starts.difference_update(affected)
        else:
            affected = w.seeds
            w.starts = set()
        self.reviewed = len(affected)
        w.starts.update(fact for fact in affected if fact in w.seeds and self._needed(w, fact))
        return affected
