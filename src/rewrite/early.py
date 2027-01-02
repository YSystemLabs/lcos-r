"""Opt-in sparse grounding with the original independent P2 verification gate."""
from collections import defaultdict
from copy import deepcopy
from itertools import product
from time import perf_counter

from src.core.search import Result
from src.core.validation import base_name, check_task, require
from src.rewrite.locality import _TaskReference, _WriterIndex
from src.rewrite.partial_transfer import _Session


def _sparse(actions):
    """Undo only the exporter's reserved auxiliary predicates, after domain checks."""
    def ordinary(terms):
        return [term for term in terms if not term[0].startswith("absent_")]

    result = {}
    for name, (params, pos, neg, add, delete) in actions.items():
        negative = list(neg) + [(p.removeprefix("absent_"), xs) for p, xs in pos if p.startswith("absent_")]
        result[name] = (params, ordinary(pos), negative, ordinary(add), ordinary(delete))
    return result


def _extend(env, variables, values, params, types):
    """Match one relation row or one requested effect, including repeated parameters."""
    new = env.copy()
    for x, value in zip(variables, values, strict=True):
        if new.setdefault(x, value) != value or params[x] not in types[value]:
            return None
    return new


class _Relations:
    """Index static positive facts locally. Never carry a relation into the next call."""

    def __init__(self, initial, names, obs, deadline):
        self.rows = defaultdict(list)
        self.lookup = {}
        self.obs, self.deadline = obs, deadline
        for name, args in initial:
            if name in names:
                self.rows[name].append(args)

    def _matches(self, term, env, params, types):
        name, variables = term
        bound = tuple(i for i, x in enumerate(variables) if x in env)
        rows = self.rows[name]
        if bound:
            if (name, bound) not in self.lookup:
                index = defaultdict(list)
                for row in rows:
                    if perf_counter() >= self.deadline:
                        raise TimeoutError
                    index[tuple(row[i] for i in bound)].append(row)
                self.lookup[name, bound] = index
            key = tuple(env[variables[i]] for i in bound)
            rows = self.lookup[name, bound].get(key, ())
        for row in rows:
            if perf_counter() >= self.deadline:
                raise TimeoutError
            self.obs.join_probes += 1
            match = _extend(env, variables, row, params, types)
            if match is not None:
                yield match

    def bindings(self, terms, params, fixed, types, choices):
        # Stream one partial assignment at a time, even for a large cross product.
        order = sorted(terms, key=lambda t: (-sum(x in fixed for x in t[1]), len(self.rows[t[0]])))
        stack = [iter((fixed,))]
        while stack:
            env = next(stack[-1], None)
            if env is None:
                stack.pop()
            elif len(stack) <= len(order):
                stack.append(self._matches(order[len(stack) - 1], env, params, types))
            else:
                domains = [(env[x],) if x in env else choices[t] for x, t in params.items()]
                yield from product(*domains)


def _ground(terms, env):
    return frozenset((p, tuple(env[x] for x in xs)) for p, xs in terms)


def _signed(pos, neg):
    for atom in pos:
        yield True, atom
    for atom in neg:
        yield False, atom


def _requests(actions, agenda):
    if agenda is None:
        for name in actions:
            yield name, (), ()
        return
    writers = defaultdict(list)
    for name, row in actions.items():
        for sign, (p, variables) in _signed(*row[3:]):
            writers[sign, p].append((name, variables))
    seen = set()
    while agenda:
        demand = agenda.pop()
        if demand in seen:
            continue
        seen.add(demand)
        sign, (p, values) = demand
        for name, variables in writers.get((sign, p), ()):
            yield name, variables, values


class EarlySession(_Session):
    """One checked model. No proof cache and no task-local data shared with verification."""

    def __init__(self, model, strategy="early"):
        require(strategy in ("product", "join", "early"), "unknown grounding strategy")
        self._grounding = strategy
        super().__init__(model, previous=None, reuse=False)

    def _make_index(self):
        # Keep the unmodified source for replay. The inherited selector and the
        # fallback both consume this private, signed search representation.
        actions = _sparse(self._parsed[3])
        self._parsed = (*self._parsed[:3], actions)
        return _WriterIndex(actions)

    def _prepare(self, task):
        t = deepcopy({k: task[k] for k in ("name", "objects", "init", "goal")})
        initial = check_task(self._source, t)
        yes, no = set(), set()
        for p in t["goal"]:
            (no if p.negated else yes).add((base_name(self._source, p.name), tuple(p.args)))
        return (_TaskReference(self._source, t, self._guards),
                (t["objects"], initial, frozenset(yes), frozenset(no)))

    def _select_moves(self, problem, mode, obs, deadline, instance_limit):
        if mode == "mapping":
            return super()._select_moves(problem, mode, obs, deadline, instance_limit)
        if self._grounding == "product":
            moves = super()._select_moves(problem, mode, obs, deadline, instance_limit)
            return moves if isinstance(moves, Result) else tuple(sorted(moves))
        try:
            return self._join(problem, mode, obs, deadline, instance_limit)
        except TimeoutError:
            return Result("timeout")

    def _join_inputs(self, problem, mode, obs, deadline):
        objects, initial, goal, forbidden = problem
        choices, actions = self._choose(mode, objects, goal, forbidden, obs)
        types = {x: self._parsed[1][t] for x, t in objects.items()}
        static = {name: [term for term in row[1] if term[0] not in self._writes]
                  for name, row in actions.items()}
        names = {p for terms in static.values() for p, _ in terms}
        relations = _Relations(initial, names, obs, deadline)
        return choices, actions, types, static, relations

    def _join(self, problem, mode, obs, deadline, instance_limit, *, possible=None, pause=None):
        # At a soft boundary the caller may restart with a completed filter.
        # Otherwise the very same generator, agenda, seen set and prefix continue.
        boundary = obs.generated + 16 if pause is not None else None
        _, initial, goal, forbidden = problem
        choices, actions, types, static, relations = self._join_inputs(problem, mode, obs, deadline)
        agenda = list(_signed(goal, forbidden)) if self._grounding == "early" else None
        moves, seen = [], set()
        for name, variables, values in _requests(actions, agenda):
            if perf_counter() >= deadline:
                return Result("timeout")
            params, pos, neg, add, delete = actions[name]
            fixed = _extend({}, variables, values, params, types)
            if fixed is None:
                continue
            for args in relations.bindings(static[name], params, fixed, types, choices):
                if perf_counter() >= deadline:
                    return Result("timeout")
                if (name, args) in seen:
                    continue
                if obs.generated >= instance_limit:
                    return Result("instance_limit")
                if pause is not None and obs.generated == boundary:
                    replacement = pause()
                    if replacement is not None:
                        return replacement
                    pause = None
                obs.generated += 1
                seen.add((name, args))
                env = dict(zip(params, args, strict=True))
                no = _ground(neg, env)
                if any(p not in self._writes and (p, xs) in initial for p, xs in no):
                    continue
                yes = _ground(pos, env)
                if possible is not None and not all(map(possible, yes)):
                    continue
                moves.append((name, args, yes, no, _ground(add, env), _ground(delete, env)))
                if agenda is not None:
                    # Include satisfied conditions as well. Other actions can undo them.
                    agenda.extend(_signed(yes, no))
        obs.loaded += len(moves)
        obs.kept += len(moves)
        obs.active_objects = len({x for move in moves for x in move[1]})
        return tuple(sorted(moves))


class CompactSession(EarlySession):
    """Keep the goal and all facts read or written by a retained move in each BFS state."""

    def __init__(self, model):
        super().__init__(model, "early")

    def _search_initial(self, problem, moves, mode):
        _, initial, yes, no = problem
        if mode == "mapping":
            return initial
        tracked = set(yes | no)
        for move in moves:
            tracked.update(*move[2:])
        return frozenset(initial.intersection(tracked))
