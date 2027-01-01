"""Renaming is an inference rule, not a key collision or a search shortcut."""
from copy import deepcopy
from dataclasses import replace
from unittest import TestCase
from unittest.mock import patch

from src.core.local_proof import Inconclusive, Meter, check_certificate
from src.core.reference import Reference
from src.core.renaming import equivalent
from src.core.search import Result
from src.experiment.p1_cases import atoms, case
from src.experiment.transfer_audit import audit_stream, raw, shadow, translated
from src.experiment.transfer_cases import FAMILIES, SEEDS, stream
from src.rewrite.transfer import TransferPlanner, partition


class CorrespondenceTests(TestCase):
    def setUp(self):
        self.old = raw(case("q", "", "a:t b:t c:t z:u", "arc a b, arc b b", "ok c, !edge c a", None))
        self.new = raw(case("p", "", "d:t e:t f:t y:u", "arc e e, arc d e", "!edge f d, ok f", None))
        self.mapping = dict(a="d", b="e", c="f", z="y")

    def test_all_objects_including_unused_and_constants(self):
        self.assertTrue(equivalent(self.old, self.new, self.mapping, {}))
        for names in ({"z"}, {"y"}):
            self.assertFalse(equivalent(self.old, self.new, self.mapping, names))
        for bad in (dict(a="d", b="e", c="f"), dict(self.mapping, a="e"),
                    dict(self.mapping, c="y", z="f"), dict(self.mapping, c="c"),
                    dict(self.mapping, x="y"), dict(self.mapping, b=["e"]), None):
            self.assertFalse(equivalent(self.old, self.new, bad, {}))

    def test_sign_role_position_extra_and_repeated_arguments(self):
        for init, goal in (("arc d e, arc e e", "ok f, edge f d"),
                           ("arc d e, arc e e", "!edge d f, ok f"),
                           ("arc e d, arc e e", "!edge f d, ok f"),
                           ("arc d e, arc e d", "!edge f d, ok f"),
                           ("arc d e, arc e e, ok f", "!edge f d"),
                           ("arc d e, arc e e, flag f", "!edge f d, ok f")):
            other = raw(case("q", "", "d:t e:t f:t y:u", init, goal, None))
            self.assertFalse(equivalent(self.old, other, self.mapping, {}))

    def test_nonisomorphic_negative_is_not_a_hit(self):
        _, m, tasks = next(stream("signal", "renamed", 197))
        self.assertEqual(partition(raw(tasks[0]))[0], partition(raw(tasks[1]))[0])
        p = TransferPlanner()
        p.update(m)
        p.plan(tasks[0])
        obs = p.plan(tasks[1])
        self.assertTrue(obs.proposals)
        self.assertEqual((obs.proof_status, obs.cache_hit), ("certified", ""))

    def test_forced_false_exhaustion_rejects_connected_graph(self):
        _, m, ts = next(stream("signal", "renamed", 197))
        self.assertEqual(partition(raw(ts[0]))[0], partition(raw(ts[2]))[0])
        p = TransferPlanner()
        p.update(m)
        p.plan(ts[0])
        with patch("src.rewrite.planner.search_grounded", return_value=Result("exhausted")):
            obs = p.plan(ts[2])
        self.assertFalse(obs.cache_hit)
        self.assertGreater(obs.proposals, 0)
        self.assertEqual(obs.primary_failure, "false_negative")
        self.assertEqual(obs.result.status, "false_negative")


class TransferTests(TestCase):
    def setUp(self):
        self.data = list(stream("hands", "renamed", SEEDS[0]))
        self.p = TransferPlanner()
        _, m, ts = self.data[0]
        self.p.update(m)
        self.assertEqual(self.p.plan(ts[0]).proof_status, "certified")
        _, self.m, tasks = self.data[1]
        self.t = tasks[0]

    def test_materialized_proof_and_immutable_origin(self):
        old = next(iter(self.p._current._cache.values()))
        self.p.update(self.m)
        obs = self.p.plan(self.t)
        rev = self.p._current
        self.assertEqual((obs.cache_hit, obs.proof_status), ("cross", "reused"))
        self.assertEqual(obs.proof_checks + obs.build_checks + obs.dfs_checks, 0)
        self.assertGreater(shadow(rev, self.t, obs)[0], 0)
        self.assertEqual(len(rev._cache), 1)
        self.assertIs(next(iter(rev._cache.values())), old)
        moved = translated(old, dict(obs.transfer_map))
        world = Reference.capture(self.m, self.t).interpreter()
        with self.assertRaisesRegex(Inconclusive, "wrong_version"):
            check_certificate(world, rev._version, moved, Meter(200000))
        with self.assertRaisesRegex(Inconclusive, "wrong_bindings"):
            check_certificate(world, old.version, replace(moved, rules=old.rules), Meter(200000))

    def test_bad_proposal_is_not_trusted(self):
        self.p.update(self.m)
        with patch("src.rewrite.transfer.proposals", return_value=iter([{}])):
            obs = self.p.plan(self.t)
        self.assertFalse(obs.transfer_map)
        self.assertEqual(obs.proof_status, "certified")

    def test_caps_and_search_limits(self):
        self.p.update(self.m)
        for field in ("MAX_OBJECTS", "MAX_CANDIDATES", "MAX_PROPOSALS"):
            with patch("src.rewrite.transfer." + field, 0):
                obs = self.p.plan(self.t, verification_limit=0)
                self.assertTrue(obs.match_limit)
                self.assertEqual(obs.result.status, "verification_limit")
                self.assertFalse(obs.cache_hit)
        with patch("src.rewrite.transfer.MAX_PROPOSALS", 0):
            self.assertEqual(self.p.plan(self.t).proof_status, "certified")
        self.assertEqual(self.p.plan(self.t, instance_limit=0).result.status, "instance_limit")

    def test_changed_guard_and_failed_update(self):
        old = self.p._current
        bad = deepcopy(self.m)
        bad.C_t["pick_guard"].requires = atoms("undeclared x")
        with self.assertRaises(ValueError):
            self.p.update(bad)
        self.assertIs(self.p._current, old)
        self.m.C_t["pick_guard"].requires = atoms("jam x")
        self.assertEqual(self.p.update(self.m).dropped, 1)
        self.assertFalse(self.p._current._buckets)
        self.assertFalse(self.p.plan(self.t).cache_hit)

    def test_no_stale_match_after_new_supplier(self):
        for v, m, tasks in self.data[1:6]:
            update = self.p.update(m)
            if v in (4, 5):
                self.assertEqual(update.dropped, 1)
                self.assertFalse(self.p._current._buckets)
            if v == 5:
                with patch("src.rewrite.planner.search_grounded", return_value=Result("exhausted")):
                    obs = self.p.plan(tasks[0])
                    self.assertEqual(obs.result.status, "false_negative")
                    self.assertFalse(obs.cache_hit)
            o = self.p.plan(tasks[0])
            if v == 5:
                self.assertEqual((o.result.status, len(o.result.plan)), ("verified", 3))
                self.assertFalse(o.cache_hit)

    def test_all_three_families_against_permutation_oracle(self):
        for family in FAMILIES:
            rows = list(audit_stream(stream(family, "renamed", 197)))
            self.assertEqual(sum(t["possible"] for t in rows), 14)
            self.assertEqual(sum(t["moved"] for t in rows), 14)
            self.assertEqual(sum(t["exact"] for t in rows), 0)
