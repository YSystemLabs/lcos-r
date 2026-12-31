"""P1 semantic regressions. No wall-clock thresholds in unit tests."""
from copy import deepcopy
from itertools import product
from time import perf_counter
import unittest
from unittest.mock import patch

from src.core.reference import Reference
from src.core.search import search_grounded
from src.core.validation import check_task
from src.experiment.p1 import check, inputs
from src.experiment.p1_cases import ORDERS, active, heldout, stress
from src.rewrite import pass3_object_pruning as pass3
from src.rewrite.planner import ARMS, PlannerSession


class GroundRelevance(unittest.TestCase):
    @staticmethod
    def facts(names):
        return frozenset(("flag", (x,)) for x in names)

    def move(self, name, pre="", neg="", add="", delete=""):
        return (name, (), *(self.facts(group) for group in (pre, neg, add, delete)))

    def test_signed_goals_and_support_including_initially_true_preconditions(self):
        # 'make_b' consumes a. A solution must restore a before finishing.
        moves = (self.move("make_b", pre="a", add="b", delete="a"),
                 self.move("restore_a", pre="b", add="a"),
                 self.move("finish", pre="ab", neg="c", add="d"),
                 self.move("clear_c", delete="c"), self.move("other", add="z"))
        kept = pass3.ground_slice(moves, self.facts("d"), frozenset())
        self.assertEqual(kept, moves[:4])
        self.assertEqual(pass3.ground_slice(moves, frozenset(), self.facts("c")), (moves[3],))
        self.assertTrue(all(a is b for a, b in zip(moves, kept)))

    def test_exhaustive_cost_on_small_signed_system(self):
        # 8 states x 27 consistent goals, including impossible and zero-step goals.
        moves = (self.move("ab", pre="a", neg="c", add="b", delete="a"),
                 self.move("ac", pre="a", add="c"), self.move("clear", pre="b", delete="c"),
                 self.move("ba", pre="b", add="a", delete="b"),
                 self.move("flip", neg="b", add="b", delete="c"))
        for signs in product((-1, 0, 1), repeat=3):
            goal, forbidden = (self.facts(k for k, s in zip("abc", signs) if s == v)
                               for v in (1, -1))
            reduced = pass3.ground_slice(moves, goal, forbidden)
            for bits in product((False, True), repeat=3):
                initial = self.facts(k for k, b in zip("abc", bits) if b)
                def solve(view):
                    result = search_grounded(initial, goal, forbidden, view, start=perf_counter(),
                                             deadline=float("inf"), max_depth=9, nodes_limit=1000)
                    self.assertIn(result.status, {"solved", "exhausted"})
                    return result.status, len(result.plan)
                self.assertEqual(solve(reduced), solve(moves), (initial, goal, forbidden))

    def test_alternative_producers_and_negative_dependencies_cannot_be_removed(self):
        groups = tuple(m[2:] for m in (self.move("a", add="a"), self.move("also_a", add="a"),
                                       self.move("del", delete="b"),
                                       self.move("last", pre="a", neg="b", add="c")))
        goals = ((True, ("flag", ("c",))),)
        for bad in (frozenset([0, 2, 3]), frozenset([0, 1, 3]), frozenset([-1]), frozenset()):
            with self.assertRaises(pass3.InvalidSlice):
                pass3._certify(groups, goals, bad)


class PreparedPlanning(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base, cls.deltas, cls.tasks = inputs()
        cls.model = cls.base
        for d in cls.deltas.values():
            cls.model = cls.model.merge(d)
        cls.cases = {t["name"]: t for t in cls.tasks}

    def test_orders_and_tasks(self):
        self.assertEqual((len(self.tasks), len(self.cases), len(heldout()), len(ORDERS)),
                         (71, 71, 20, 24))
        for order in ORDERS:
            s = self.base
            previous = set()
            for i in range(5):
                if i:
                    s = s.merge(self.deltas[order[i - 1]])
                tasks = active(self.tasks, order, i)
                self.assertTrue(previous <= {t["name"] for t in tasks})
                for t in tasks:
                    check_task(s, t)
                previous = {t["name"] for t in tasks}
            self.assertEqual(len(previous), 71)

    def test_stage_four_unchanged_external_semantics(self):
        orig = self.model.to_json()
        for arm in ARMS:
            session = PlannerSession(self.model, arm)
            for t in self.tasks:
                with self.subTest(name=t["name"], arm=arm):
                    obs = session.plan(t)
                    check(t, obs)
                    self.assertLessEqual(obs.kept, obs.loaded)
                    self.assertLessEqual(obs.loaded, obs.generated)
        self.assertEqual(self.model.to_json(), orig)

    def test_frozen_source_and_no_label_access(self):
        s = deepcopy(self.model)
        session = PlannerSession(s, "full")
        s.A_t.clear()
        t = self.cases["checkout_chain"]
        changed = dict(t, name="other", expected_status="unsolvable", expected_length=999)
        first = session.plan(t)
        second = session.plan(changed)
        self.assertEqual(first.result.plan, second.result.plan)
        self.assertEqual(second.result.status, "verified")
        self.assertEqual(second.result.bindings, first.result.bindings)
        Reference.capture(self.model, t).interpreter().replay(second.result.plan)

    def test_concrete_tuple_elimination(self):
        t = next(t for t in stress() if t["name"] == "parallel_8")
        base = PlannerSession(self.model, "demand").plan(t)
        sliced = PlannerSession(self.model, "slice").plan(t)
        check(t, base)
        check(t, sliced)
        self.assertEqual(base.kept, 11)
        self.assertEqual(sliced.kept, 3)
        self.assertEqual(sliced.active_objects, 4)
        self.assertLess(sliced.result.bindings, base.result.bindings)

    def test_unknowns_never_promoted(self):
        session = PlannerSession(self.model, "full")
        for key, status in (("max_depth", "depth_limit"), ("timeout_ms", "timeout"),
                            ("nodes_limit", "binding_limit"), ("instance_limit", "instance_limit")):
            obs = session.plan(self.cases["kitchen_prepare"], **{key: 0})
            self.assertEqual((obs.result.status, obs.primary_failure), (status, ""))
        self.assertEqual(session.plan(self.cases["archive_veto"], verification_limit=0).result.status,
                         "verification_limit")

    def test_certificate_failure_and_false_negative_are_visible_after_recovery(self):
        session = PlannerSession(self.model, "full")
        t = self.cases["archive_chain"]
        with patch.object(pass3, "_select", return_value=frozenset()):
            obs = session.plan(t)
            self.assertEqual(obs.primary_failure, "invalid_slice")
            check(t, obs, recovery=True)
            with self.assertRaises(AssertionError):
                check(t, obs)
        with patch.object(pass3, "ground_slice", return_value=()):
            obs = session.plan(t)
            self.assertEqual(obs.primary_failure, "false_negative")
            check(t, obs, recovery=True)
            limited = session.plan(t, instance_limit=obs.generated - 1)
            self.assertEqual(limited.result.status, "instance_limit")
            self.assertLess(limited.generated, obs.generated)

    def test_rolled_back_plan_obeys_original_constraint(self):
        session = PlannerSession(self.model, "full")
        t = self.cases["kitchen_uncooked"]
        # Simulate a corrupt task view bypassing both the certificate and the guard.
        bad = ("serve", ("x", "t", "r"), frozenset(), frozenset(),
               frozenset({("served", ("x",)), ("on", ("x", "t")), ("sliced", ("x",)),
                          ("hand_free", ("r",))}), frozenset({("on", ("x", "s"))}))
        with patch.object(pass3, "ground_slice", return_value=(bad,)):
            obs = session.plan(t)
        self.assertEqual(obs.primary_failure, "rejected")
        self.assertEqual(obs.result.status, "unsolvable")
