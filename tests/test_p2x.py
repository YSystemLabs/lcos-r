"""Adversarial checks for routing, source completeness and evidence transfer."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from src.core import ActionTemplate, Predicate, TypedParam
from src.core.local_proof import Inconclusive, Meter, check_certificate
from src.core.pddl_generator import generate_domain, generate_strips_pair
from src.core.prebound import reachable
from src.core.reference import Reference, ReplayError
from src.core.search import Result, search
from src.experiment.p1_cases import atoms, case
from src.experiment.p2_audit import compare
from src.experiment.p2x_audit import _check_index, _versions
from src.experiment.p2x_cases import ROUTES, routing, versions
from src.rewrite.locality import LocalSession
from src.rewrite.routing import RoutingSession
from src.rewrite.versioned import VersionedPlanner
from tests.test_world import small_model, worlds


class RoutingTests(TestCase):
    def test_task_specific_export_preserves_negative_goals(self):
        model, tasks = routing("valve", "shared", 2)
        domain = generate_domain(model)
        for t in tasks:
            d, p = generate_strips_pair(model, t)
            self.assertIn("absent_sealed", d)
            self.assertNotIn("(not ", p)
            r = search(d, p)
            if t["expected_status"] == "unsolvable":
                self.assertEqual(r.status, "exhausted")
            else:
                self.assertEqual(len(r.plan), t["expected_length"])
                Reference.capture(model, t).interpreter().replay(r.plan)
        self.assertEqual(domain, generate_domain(model))
        self.assertNotIn("absent_sealed", domain)

    def test_task_specific_export_normalizes_alias(self):
        _, model, _ = next(versions(0))
        t = case("empty", "", "x:panel", "", "!display x", 0)
        d, p = generate_strips_pair(model, t)
        self.assertIn("absent_done_0", d)
        self.assertIn("absent_done_0", p)
        self.assertEqual(search(d, p).status, "solved")
        t["init"] = atoms("done_0 x")
        self.assertEqual(search(*generate_strips_pair(model, t)).status, "exhausted")

    def test_handwritten_world(self):
        model = small_model()
        original = LocalSession(model, "indexed")
        sessions = [RoutingSession(model, p) for p in ROUTES]
        for t, _, _, _, length in worlds():
            source = Reference.capture(model, t).interpreter()
            self.assertEqual(reachable(source, Meter(200000)), length is not None)
            for s in sessions:
                compare(t, original.plan(t), s.plan(t))

    def test_invalid_successor(self):
        model, tasks = routing("grip", "locked", 2)
        model.A_t["pick"].effects = atoms("holding r x, !hand_free r")
        world = Reference.capture(model, tasks[1]).interpreter()
        with self.assertRaises(ReplayError):
            reachable(world, Meter(200000))
        obs = RoutingSession(model, "bound").plan(tasks[1])
        self.assertEqual((obs.primary_failure, obs.result.status), ("rejected", "rejected"))

    def test_threshold_and_label_independence(self):
        for mode, size, expected in [("free", 4, "bound"), ("free", 5, "local"),
                                     ("delayed", 4, "local"), ("linked", 8, "bound")]:
            model, tasks = routing("dispatch", mode, size)
            planner = RoutingSession(model)
            t = dict(tasks[0], name="arbitrary", expected_status="verified")
            obs = planner.plan(t, max_depth=12)
            self.assertEqual((obs.route, obs.result.status), (expected, "unsolvable"))
            self.assertFalse(planner.plan(tasks[2]).route)

    def test_budgets_and_failed_certificate(self):
        m, tasks = routing("valve", "free", 5)
        for policy in ROUTES:
            s = RoutingSession(m, policy)
            for limit in (0, 1, 4):
                obs = s.plan(tasks[0], verification_limit=limit)
                self.assertEqual(obs.result.status, "verification_limit")
                self.assertLessEqual(obs.dfs_checks + obs.build_checks + obs.proof_checks, limit)
            self.assertEqual(s.plan(tasks[0], instance_limit=0).result.status, "instance_limit")
        with patch("src.rewrite.proof.check_certificate", return_value=False):
            obs = RoutingSession(m).plan(tasks[0])
            self.assertEqual((obs.result.status, obs.proof_status), ("unsolvable", "not_certified"))
            self.assertGreater(obs.dfs_checks, 0)

    def test_true_goal_invalidates_exhaustion(self):
        m, tasks = routing("valve", "free", 2)
        with patch("src.rewrite.planner.search_grounded", return_value=Result("exhausted")):
            obs = RoutingSession(m, "bound").plan(tasks[2])
        self.assertEqual(obs.primary_failure, "false_negative")
        self.assertEqual(obs.result.status, "false_negative")


class RevisionTests(TestCase):
    def setUp(self):
        self.v = list(versions(0))
        self.planner = VersionedPlanner("both")
        _, self.model, self.tasks = self.v[0]
        self.planner.update(self.model)

    def test_full_history(self):
        data = list(_versions(0))
        self.assertEqual(sum(r["changed"] for r in data), 14)
        self.assertEqual(sum(r["dropped"] for r in data), 26)
        self.assertEqual(sum(bool(r["hit"]) for r in data), 49)

    def test_objects_goals_and_initials_are_part_of_the_key(self):
        p, t = self.planner, self.tasks[0]
        self.assertEqual(p.plan(t).proof_status, "certified")
        self.assertEqual(p.plan(dict(t, name="other")).cache_hit, "same")
        for edit in (dict(objects={"x": "unit"}), dict(init=atoms("decor x")),
                     dict(goal=atoms("done_1 x")), dict(goal=atoms("display x, !decor x"))):
            obs = p.plan(dict(t, **edit))
            self.assertEqual(obs.proof_status, "certified")
            self.assertFalse(obs.cache_hit)
        self.assertEqual(p.plan(dict(t, goal=atoms("!display x"))).result.status, "verified")
        self.assertEqual(p.plan(dict(t, init=atoms("permit_0 x"))).result.status, "verified")
        self.assertEqual(p.plan(dict(t, objects={})).result.status, "invalid")
        self.assertFalse(p.plan(t, instance_limit=0).cache_hit)

    def test_caller_mutation_and_failed_update_are_isolated(self):
        p, t = self.planner, self.tasks[0]
        p.plan(t)
        old = p._current
        self.model.C_t["finish_0_guard"].requires = []
        with self.assertRaises(ValueError):
            p.update(self.model)
        self.assertIs(p._current, old)
        self.assertEqual(p.plan(t).cache_hit, "same")
        self.model.C_t["finish_0_guard"].requires = atoms("!deny_0 x")
        self.assertEqual(p.update(self.model).dropped, 1)
        self.assertEqual(p.plan(t).result.status, "verified")

    def test_wrong_version_and_stale_evidence(self):
        p, t = self.planner, self.tasks[0]
        p.plan(t)
        cert = next(iter(p._current._cache.values()))
        p.update(self.v[1][1])
        world = Reference.capture(self.v[1][1], t).interpreter()
        with self.assertRaisesRegex(Inconclusive, "wrong_version"):
            check_certificate(world, p._current._version, cert, Meter(1000))
        self.assertEqual(p.plan(t).cache_hit, "cross")
        self.assertEqual(p.plan(t).cache_hit, "same")
        self.assertEqual(p.update(self.v[2][1]).dropped, 1)
        with patch("src.rewrite.planner.search_grounded", return_value=Result("exhausted")):
            obs = p.plan(t)
            self.assertEqual(obs.primary_failure, "false_negative")
            self.assertFalse(obs.cache_hit)
        self.assertEqual(p.plan(t).result.status, "verified")

    def test_delete_through_alias_and_new_negative_condition(self):
        p, m = self.planner, deepcopy(self.model)
        t = case("negative", "", "x:panel", "done_0 x", "!display x", None)
        self.assertEqual(p.plan(t).proof_status, "certified")
        m.A_t["reset"] = ActionTemplate("reset", [TypedParam("x", "unit")],
                                        atoms("!decor x"), [Predicate("display", ["x"], True)])
        self.assertEqual(p.update(m).dropped, 1)
        _check_index(LocalSession(m, "indexed"), p._current)
        self.assertEqual(p.plan(t).result.status, "verified")
        del m.A_t["reset"]
        p.update(m)
        _check_index(LocalSession(m, "indexed"), p._current)
        self.assertEqual(p.plan(t).proof_status, "certified")

    def test_no_cache_of_unknown_or_bypassed_proof(self):
        p, t = self.planner, self.tasks[0]
        self.assertEqual(p.plan(t, verification_limit=0).result.status, "verification_limit")
        with patch("src.rewrite.proof.check_certificate", return_value=False):
            self.assertEqual(p.plan(t).proof_status, "not_certified")
        self.assertEqual(p.update(self.v[1][1]).carried, 0)
        self.assertEqual(p.plan(t).proof_status, "certified")

    def test_positive_replayed_even_after_update(self):
        p = self.planner
        for v in (2, 3):
            _, model, tasks = self.v[v]
            p.update(model)
            obs = p.plan(tasks[0])
            self.assertEqual(obs.result.status, tasks[0]["expected_status"])
            self.assertFalse(obs.cache_hit)
            if v == 2:
                old_plan = obs.result.plan
        with self.assertRaises(ReplayError):
            Reference.capture(model, tasks[0]).interpreter().replay(old_plan)
