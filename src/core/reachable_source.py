"""Independent source-side over-approximation. No planning view, facts or witnesses."""
from collections import defaultdict

from src.core.indexed_source import IndexedSource
from src.core.validation import base_name


class _Stop(Exception):
    pass


class _Allowance:
    """Sub-budget charged against the existing source-verification allowance."""

    def __init__(self, meter, cap, divisor=3):
        self.meter = meter
        self.remaining = min(cap, max(0, (meter.limit - meter.spent) // divisor))

    def charge(self):
        if self.remaining <= 0:
            raise _Stop
        self.meter.charge()
        self.remaining -= 1


class _Refilter(Exception):
    """Discard an unfiltered prefix only after forward saturation succeeded."""


class _ProbeMeter:
    """Pause the original source iterator immediately before its 33rd charge."""

    def __init__(self, meter, attempt):
        self.meter, self.attempt = meter, attempt
        self.remaining = 32

    def charge(self):
        if self.remaining == 0:
            self.remaining = -1
            possible = self.attempt()
            if possible is not None:
                raise _Refilter(possible)
        self.meter.charge()
        if self.remaining > 0:
            self.remaining -= 1


class ReachableSource(IndexedSource):
    """Saturate from source declarations. On any loss of a used premise, start afresh."""

    def __init__(self, source, limit, incremental, *, probe=False, index_seeds=False):
        super().__init__(source)
        self.probe = probe
        self.resume = False
        self.pattern = None
        self.limit = limit
        self.incremental = incremental
        self.adds = {base_name(source, e.name) for a in source.A_t.values()
                     for e in a.effects if not e.negated}
        self.seed_names = self.adds if index_seeds else None
        self.conditions = {}
        self.triggers = defaultdict(list)
        self.unconditional = []
        for action in source.A_t.values():
            if all(p.negated for p in action.effects):
                continue
            terms = list(action.preconditions)
            for guard in source.C_t.values():
                if action.name in guard.actions:
                    terms.extend(guard.requires)
            # A changing negative requirement can be repaired. Dropping it from
            # this analysis enlarges the set of possible facts.
            terms = [p for p in terms if not p.negated or base_name(source, p.name) not in self._writers]
            self.conditions[action.name] = terms
            if not any(base_name(source, p.name) in self.adds for p in terms):
                self.unconditional.append(action)
            for p in terms:
                self.triggers[not p.negated, base_name(source, p.name)].append((action, tuple(p.args)))
        self.clear()

    def clear(self):
        self.version = None
        self.omitted = False
        self.reached = set()
        self.required = set()
        self.forbidden = set()
        self.context = None

    def _derive(self, w, a, pattern, values, work, pending):
        work.charge()
        for args in self._bindings(w, a, pattern, values, work):
            work.charge()
            env = {p.name: v for p, v in zip(a.parameters, args, strict=True)}
            positive, negative = set(), set()
            for p in self.conditions[a.name]:
                fact = w._fact(p, env)
                if p.negated:
                    if fact in w.initial:
                        break
                    negative.add(fact)
                elif fact in w.initial or fact in self.reached:
                    positive.add(fact)
                else:
                    break
            else:
                for effect in a.effects:
                    if not effect.negated:
                        fact = w._fact(effect, env)
                        if fact not in self.reached:
                            self.reached.add(fact)
                            pending.append((True, fact))
                            self.required.update(positive)
                            self.forbidden.update(negative)

    def _saturate(self, world, work, current, change, obs):
        if self.incremental and self.version is current:
            obs.source_forward_mode = "repeat"
            return
        extend = self.incremental and change is not None and change.previous is self.version and not self.omitted
        pending = []
        if extend:
            for p in change.remove:
                work.charge()
                atom = world._fact(p, {})
                if atom in self.required or atom in self.reached:
                    extend = False
                pending.append((False, atom))
            for p in change.add:
                work.charge()
                atom = world._fact(p, {})
                if atom in self.forbidden:
                    extend = False
                if (atom[0] in self.adds and hasattr(world, "starts")
                        and atom not in world.starts):
                    continue
                pending.append((True, atom))
        if extend:
            obs.source_forward_mode = "delta"
            self.reached.update(fact for sign, fact in pending if sign and fact[0] in self.adds)
        else:
            obs.source_forward_mode = "rebuild"
            self.reached.clear()
            self.required.clear()
            self.forbidden.clear()
            self.omitted = False
            pending.clear()
            if hasattr(world, "leaves"):
                for atom in world.leaves.origins(world, work, self, obs):
                    self.reached.add(atom)
                    pending.append((True, atom))
            else:
                if self.pattern is not None:
                    symbol, edge, index = self.pattern
                    goals = {world._fact(p, {}) for p in world.task["goal"]}
                initial = world.initial if self.seed_names is None else world.seeds
                for atom in getattr(world, "starts", initial):
                    work.charge()
                    if self.pattern is not None and atom[0] == symbol:
                        for pair in world.postings.get((edge, index, atom[1][0]), ()):
                            work.charge()
                            obs.source_terminal_rows += 1
                            end = pair[1 - index]
                            if (symbol, (end,)) in goals or world.postings.get((edge, index, end)):
                                break
                        else:
                            self.omitted = True
                            obs.source_terminal_skips += 1
                            continue
                    if atom[0] in self.adds:
                        self.reached.add(atom)
                        pending.append((True, atom))
            for a in self.unconditional:
                self._derive(world, a, (), (), work, pending)
        while pending:
            work.charge()
            sign, (name, args) = pending.pop()
            for action, variables in self.triggers.get((sign, name), ()):
                self._derive(world, action, variables, args, work, pending)
        self.version = current

    def extract(self, world, meter):
        if self.context is None or world.sig is not self._source:
            return super().extract(world, meter)
        version, change, obs = self.context
        if self.probe and self.resume:
            def attempt():
                possible = self._possible(world, meter, version, change, obs)
                if possible is None:
                    obs.source_resumed += 32
                return possible

            probe = _ProbeMeter(meter, attempt)
            try:
                full = super().extract(world, probe)
            except _Refilter as exc:
                possible, = exc.args
            else:
                if probe.remaining >= 0:
                    obs.source_forward_mode = "backward"
                    self.clear()
                return full
            finally:
                obs.probe_checks += 32 - max(probe.remaining, 0)
            return super().extract(world, meter, possible=possible)
        if self.probe:
            # The source decides for itself. A completed probe is an ordinary
            # unfiltered scope. Never use the partial output of an aborted one.
            before = meter.spent
            try:
                full = super().extract(world, _Allowance(meter, 32, divisor=1))
            except _Stop:
                pass
            else:
                obs.source_forward_mode = "backward"
                self.clear()
                return full
            finally:
                obs.probe_checks += meter.spent - before
        possible = self._possible(world, meter, version, change, obs)
        return super().extract(world, meter, possible=possible)

    def _possible(self, world, meter, version, change, obs):
        start = meter.spent
        try:
            self._saturate(world, _Allowance(meter, self.limit), version, change, obs)
        except _Stop:
            self.clear()
            obs.source_forward_mode = "bypass"
            possible = None
        except Exception:
            self.clear()
            raise
        else:
            obs.source_forward_facts = len(self.reached)

            def possible(fact):
                return fact in world.initial or fact in self.reached
        finally:
            obs.source_forward_checks += meter.spent - start
        return possible
