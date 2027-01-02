"""Opt-in planning on controlled revision streams. No plan or proof memoization."""
from collections import defaultdict
from threading import Lock
from time import perf_counter

from src.core.indexed_source import IndexedSource, SourceReference
from src.core.minimum import confirm_minimum
from src.core.task_stream import TaskStore
from src.core.validation import base_name, check_task, require
from src.rewrite.early import CompactSession, _Relations, _extend
from src.rewrite.locality import _TaskReference


class _Rows(_Relations):
    """Planner-local columns. The source index never reads these tables."""

    def __init__(self, index, obs, deadline):
        self.rows, self.columns = index.rows, index.columns
        self.obs, self.deadline = obs, deadline

    def _probe(self):
        self.obs.join_probes += 1

    def _matches(self, term, env, params, types):
        name, variables = term
        rows = self.rows[name]
        for i, x in enumerate(variables):
            if x in env:
                bucket = self.columns.get((name, i, env[x]), ())
                if len(bucket) < len(rows):
                    rows = bucket
        for row in rows:
            if perf_counter() >= self.deadline:
                raise TimeoutError
            self._probe()
            match = _extend(env, variables, row, params, types)
            if match is not None:
                yield match


class _PlanningIndex:
    def __init__(self, solver, task):
        self.objects = task["objects"]
        self.types = {x: solver._parsed[1][t] for x, t in self.objects.items()}
        self.choices = defaultdict(list)
        for x in sorted(self.objects):
            for t in self.types[x]:
                self.choices[t].append(x)
        self.static = {name: [term for term in row[1] if term[0] not in solver._writes]
                       for name, row in solver._parsed[3].items()}
        self.rows = {p: set() for terms in self.static.values() for p, _ in terms}
        self.columns = defaultdict(set)
        self.seed_names = getattr(solver, "seed_names", None)
        self.seeds = set() if self.seed_names is not None else None
        self.initial = set(check_task(solver._source, task))
        for name, args in self.initial:
            self._write(name, args, True)

    def _write(self, name, args, insert):
        if self.seeds is not None and name in self.seed_names:
            if insert:
                self.seeds.add((name, args))
            else:
                self.seeds.remove((name, args))
        if name not in self.rows:
            return
        if insert:
            self.rows[name].add(args)
        else:
            self.rows[name].remove(args)
        for i, v in enumerate(args):
            key = name, i, v
            if insert:
                self.columns[key].add(args)
            else:
                self.columns[key].remove(args)
                if not self.columns[key]:
                    del self.columns[key]

    def update(self, change):
        for p in change.remove:
            fact = p.name, tuple(p.args)
            self.initial.remove(fact)
            self._write(*fact, False)
        for p in change.add:
            fact = p.name, tuple(p.args)
            self.initial.add(fact)
            self._write(*fact, True)

    def problem(self, source, goal):
        yes, no = set(), set()
        for p in goal:
            (no if p.negated else yes).add((base_name(source, p.name), tuple(p.args)))
        return self.objects, self.initial, frozenset(yes), frozenset(no)


class _Engine(CompactSession):
    def __init__(self, source, mode, require_shortest):
        super().__init__(source)
        self.require_shortest = require_shortest
        self.fast_input = mode in ("input", "both")
        self.fast_source = mode in ("source", "both")
        if self.fast_source:
            self._support = IndexedSource(self._source)
        self.reset()

    def reset(self):
        self.revision = self.planning = self.reference = None
        self.route = "snapshot"

    def _sync(self, store, task):
        if self.revision is store.head:
            self.route = "repeat"
            return
        change = store.change
        try:
            if change is not None and self.revision is change.previous:
                self.route = "delta"
                if self.fast_input:
                    self.planning.update(change)
                if self.fast_source:
                    self.reference.world.update(task, change.add, change.remove)
            else:
                self.route = "snapshot" if change is None else "gap"
                if self.fast_input:
                    self.planning = _PlanningIndex(self, task)
                if self.fast_source:
                    self.reference = SourceReference(self._source, task, self._guards, self._support)
            self.revision = store.head
        except Exception:
            # A partially updated pair of views must never survive a failed sync.
            self.reset()
            raise

    def _prepare(self, store):
        task = store.task()
        self._sync(store, task)
        if self.fast_input:
            problem = self.planning.problem(self._source, task["goal"])
        else:
            _, problem = super()._prepare(dict(task, init=list(task["init"])))
        ref = self.reference if self.fast_source else _TaskReference(self._source, task, self._guards)
        return ref, problem

    def _join_inputs(self, problem, mode, obs, deadline):
        if not self.fast_input:
            return super()._join_inputs(problem, mode, obs, deadline)
        _, _, yes, no = problem
        idx = self.planning
        chosen = self._index.select(self._parsed[3], idx.choices, yes, no, obs)
        return idx.choices, chosen, idx.types, idx.static, _Rows(idx, obs, deadline)

    def _search_initial(self, problem, moves, mode):
        if mode == "mapping":
            return frozenset(problem[1])
        return super()._search_initial(problem, moves, mode)

    def _verify(self, ref, problem, mode, result, limit, obs):
        replay = ref
        if self.fast_source and mode != "mapping" and result.status == "solved":
            replay = ref.for_plan(result.plan)
        checked = super()._verify(replay, problem, mode, result, limit, obs)
        if self.require_shortest and checked.status == "verified" and obs.proof_status != "witness_repaired":
            return confirm_minimum(ref, self._support, checked, limit, obs)
        return checked


class IncrementalSession:
    """One private model and stream. Pass the last returned revision to reads and writes.

    load() accepts a complete authoritative task. apply() performs an actual edit.
    Call invalidate() when the stream is known incomplete, then resync with load().
    """

    def __init__(self, model, mode="both", *, require_shortest=False):
        require(mode in ("input", "source", "both"), "unknown incremental mode")
        self._initialize(_Engine(model, mode, require_shortest))

    def _initialize(self, engine):
        self._engine = engine
        self._store = TaskStore(self._engine._source)
        self._lock = Lock()

    def load(self, task, *, hint=None):
        """Never trust external hints. Always read and validate the entire snapshot."""
        with self._lock:
            self._engine.reset()
            return self._store.load(task)

    def apply(self, revision, *, add=(), remove=(), goal=None):
        with self._lock:
            return self._store.apply(revision, add=add, remove=remove, goal=goal)

    def invalidate(self):
        with self._lock:
            self._engine.reset()
            self._store.invalidate()

    def plan(self, revision, **budgets):
        with self._lock:
            self._store.expect(revision)
            obs = self._engine.plan(self._store, **budgets)
            obs.route = self._engine.route
            if (obs.primary_failure or obs.result.status == "uncertified"
                    or (getattr(self._engine, "repair_projected", False)
                        and obs.proof_status == "projected_goal")):
                self._engine.reset()
            return obs
