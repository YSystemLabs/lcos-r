"""Safety and performance invariants of sparse signed grounding."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from src.core import SemanticSignature
from src.core.reference import Reference
from src.experiment.early_audit import check_moves
from src.experiment.early_cases import ARMS, LIMITS, workload
from src.experiment.p1 import check
from src.experiment.p1_cases import case
from src.experiment.partial_cases import workload as partial
from src.experiment.transfer_cases import _action, _pred, _signal
from src.rewrite.early import EarlySession


class EarlyTests(TestCase):
    def compare_all(self, model, task):
        for arm in ARMS:
            with self.subTest(arm=arm):
                s = EarlySession(model, arm)
                check(task, s.plan(task, **LIMITS))
                if arm == "early":
                    check_moves(s, task, Reference.capture(model, task).interpreter())

    def test_new_route_cut_detour_shortcut(self):
        m, tasks = workload("signal", 1000, 1373)
        p = EarlySession(m)
        for t, moves, objects in zip(tasks, (7, 7, 7, 9, 9), (8, 8, 8, 9, 9), strict=True):
            o = p.plan(t, **LIMITS)
            check(t, o)
            self.assertEqual((o.kept, o.active_objects), (moves, objects))
        self.assertEqual(o.result.status, "verified")
        self.assertEqual(len(o.result.plan), 2)
        self.assertEqual(EarlySession(m, "product").plan(tasks[0], instance_limit=50).result.status,
                         "instance_limit")

    def test_connected_unseeded_chain_can_expand_scope(self):
        m, (t,) = workload("signal", 100, 1373, ("incoming",))
        o = EarlySession(m).plan(t)
        check(t, o)
        self.assertEqual((o.kept, o.active_objects), (99, 100))

    def test_guard_can_be_repaired_or_positive_condition_created(self):
        for condition, start, effect in (("cut a b", "link a b, cut a b", "!cut x y"),
                                         ("link a b", "", "link x y")):
            with self.subTest(condition=condition):
                m = SemanticSignature(S_t={"object": None})
                _signal(m)
                _action(m, "repair", "x:site y:site", "", effect)
                t = case("fix", "", "a:site b:site", "seen a, " + start, "arrived b", 2)
                self.compare_all(m, t)

    def test_join_multiple_static_atoms_and_repeated_variables(self):
        m = SemanticSignature(S_t={"object": None, "site": "object", "special": "site"})
        for p in ("left", "right", "at", "allowed"):
            _pred(m, p, "site site")
        _action(m, "connect", "x:site y:special z:site", "left x y, right y z",
                "at x z", "allowed y y")
        t = case("pairs", "", "a:site b:site c:site d:special",
                 "left a b, right b c, allowed b b, left a d, right d c, allowed d b",
                 "at a c", None)
        self.compare_all(m, t)
        t["init"] += case("extra", "", "", "allowed d d", "", None)["init"]
        self.compare_all(m, dict(t, expected_status="verified", expected_length=1))

    def test_repeated_effect_and_narrower_parameter(self):
        m = SemanticSignature(S_t={"object": None, "special": "object"})
        _pred(m, "pair", "object object")
        _action(m, "same", "x:special", "", "pair x x")
        for goal, length in (("pair a b", None), ("pair b b", None), ("pair a a", 1)):
            t = case("pairs", "", "a:special b:object", "", goal, length)
            self.compare_all(m, t)
            self.assertEqual(EarlySession(m).plan(t).generated, int(length is not None))

    def test_true_initial_condition_must_be_restored(self):
        m = SemanticSignature(S_t={"object": None})
        for p in ("ready", "stage", "done"):
            _pred(m, p, "object")
        _action(m, "start", "x:object", "ready x", "!ready x, stage x")
        _action(m, "restore", "x:object", "stage x", "ready x")
        _action(m, "finish", "x:object", "stage x, ready x", "done x")
        self.compare_all(m, case("r", "", "a:object", "ready a", "done a", 3))

    def test_delete_goal_alias_subtype_and_negative_guard(self):
        m, tasks = partial("locks", 12, 643, ("grow", "blocked", "live"))
        for t in tasks:
            self.compare_all(m, t)
        m.views["closed_door"] = {"base": "sealed", "param_types": ["door"]}
        for literal in tasks[-1]["goal"]:
            literal.name = "closed_door"
        self.compare_all(m, tasks[-1])

    def test_zero_arity_and_multi_effect_duplicate(self):
        m = SemanticSignature(S_t={"object": None})
        for p in ("x", "y", "z"):
            _pred(m, p, "")
        _action(m, "flip", "", "x", "!x, y, z")
        t = case("tiny", "", "", "x", "!x, y, z", 1)
        self.compare_all(m, t)
        self.assertEqual(EarlySession(m).plan(t, instance_limit=1).generated, 1)

    def test_unbound_extra_parameters_and_empty_type(self):
        m = SemanticSignature(S_t={"object": None, "tool": "object"})
        _pred(m, "result", "object")
        _action(m, "work", "x:object t:tool", "", "result x")
        for extra, length, size in (("", None, 0), ("k:tool z:tool", 1, 2)):
            t = case("tools", "", "a:object " + extra, "", "result a", length)
            self.compare_all(m, t)
            self.assertEqual(EarlySession(m).plan(t).generated, size)

    def test_budget_limits_are_unknown(self):
        m, (negative, positive) = workload("signal", 10, 1, ("fixed_no", "fixed_yes"))
        s = EarlySession(m)
        for field, expected in (("max_depth", "depth_limit"), ("nodes_limit", "binding_limit"),
                                ("instance_limit", "instance_limit"), ("timeout_ms", "timeout"),
                                ("verification_limit", "verification_limit")):
            o = s.plan(negative, **{field: 0})
            self.assertEqual((o.result.status, o.primary_failure), (expected, ""))
        check(positive, s.plan(positive))

    def test_injected_omission_cannot_certify_false_negative(self):
        m, (t,) = workload("signal", 10, 1, ("fixed_yes",))
        s = EarlySession(m)
        with patch.object(s, "_join", return_value=()):
            recovered = s.plan(t)
            self.assertEqual(recovered.primary_failure, "false_negative")
            check(t, recovered, recovery=True)
            self.assertEqual(s.plan(t, verification_limit=0).result.status, "verification_limit")
            self.assertEqual(s.plan(t, instance_limit=2).result.status, "instance_limit")

    def test_malformed_input_and_session_isolation(self):
        model, (t,) = workload("signal", 10, 1, ("fixed_yes",))
        s = EarlySession(model)
        model.A_t.clear()
        original = deepcopy(t)
        check(t, s.plan(t))
        self.assertEqual(original, t)
        bad = deepcopy(t)
        bad["init"][0].args[0] = "unknown"
        self.assertEqual(s.plan(bad).result.status, "invalid")
        check(t, s.plan(t))
        with self.assertRaises(ValueError):
            EarlySession(model, "other")
