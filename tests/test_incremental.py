"""Trusted edits, independent source indexes, stale reads and failure containment."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from src.core import SemanticSignature
from src.core.task_stream import Revision, StaleRevision
from src.experiment.incremental_audit import faults, recovery, source_check
from src.experiment.incremental_cases import FAMILIES, LIMITS, SEEDS, stream
from src.experiment.p1 import check
from src.experiment.p1_cases import atoms, case
from src.experiment.transfer_cases import _action, _pred, _signal
from src.rewrite.incremental import IncrementalSession


class StreamTests(TestCase):
    def test_arms_apply_real_edits_and_do_not_cache_answers(self):
        for family in FAMILIES:
            m, rows = stream(family, 10, SEEDS[0])
            for mode in ("input", "source", "both"):
                solver = IncrementalSession(m, mode)
                for i, frame in enumerate(rows):
                    r = solver.apply(r, **frame.update) if i else solver.load(frame.task)
                    o = solver.plan(r, **LIMITS)
                    check(frame.expected(), o)
                    self.assertEqual(o.route, "delta" if i else "snapshot")
                again = solver.plan(r, nodes_limit=0)
                self.assertEqual((again.route, again.result.status), ("repeat", "binding_limit"))

    def test_token_identity_gap_and_resync(self):
        m, rows = stream("signal", 10, 3)
        a, b = IncrementalSession(m), IncrementalSession(m)
        first = a.load(rows[0].task)
        for token in (b.load(rows[0].task), Revision(first.number), None, deepcopy(first)):
            with self.assertRaises(StaleRevision):
                a.plan(token)
        a.plan(first)
        middle = a.apply(first, **rows[1].update)
        current = a.apply(middle, **rows[2].update)
        with self.assertRaises(StaleRevision):
            a.apply(first, **rows[1].update)
        self.assertEqual(a.plan(current).route, "gap")
        a.invalidate()
        with self.assertRaises(StaleRevision):
            a.plan(current)
        new = a.load(rows[8].task, hint={})
        check(rows[8].expected(), a.plan(new))
        with self.assertRaises(StaleRevision):
            a.plan(current)

    def test_malformed_resync_fails_closed(self):
        m, rows = stream("signal", 10, 3)
        a = IncrementalSession(m)
        r = a.load(rows[0].task)
        with self.assertRaises(ValueError):
            a.load(dict(rows[0].task, goal=atoms("seen missing")))
        with self.assertRaises(StaleRevision):
            a.plan(r)

    def test_transaction_validation_and_caller_mutation(self):
        m = SemanticSignature(S_t={"object": None})
        _signal(m)
        a = IncrementalSession(m)
        task = case("t", "", "a:site b:site", "seen a", "arrived b", None)
        r = a.load(task)
        task["objects"].clear()
        task["init"].clear()
        m.A_t.clear()
        for kwargs in (dict(add=atoms("link a b, link a b")), dict(add=atoms("seen a")),
                       dict(remove=atoms("link a b")), dict(add=atoms("link a b"), goal=atoms("seen c")),
                       dict(remove=atoms("seen a"), add=atoms("link b c"))):
            with self.assertRaises(ValueError):
                a.apply(r, **kwargs)
            self.assertEqual(a.plan(r).result.status, "unsolvable")
        terms = atoms("link a b")
        r = a.apply(r, add=terms)
        terms[0].args[:] = ["b", "a"]
        self.assertEqual(a.plan(r).result.plan, ("relay(a, b)",))

    def test_type_change_with_same_name(self):
        m = SemanticSignature(S_t={"object": None, "carrier": "site"})
        _signal(m)
        m.A_t["relay"].parameters[0].type_name = "carrier"
        s = IncrementalSession(m)
        for kind, length in (("carrier", 1), ("site", None), ("carrier", 1)):
            task = case("t", "", f"a:{kind} b:site", "seen a, link a b", "arrived b", length)
            o = s.plan(s.load(task, hint=[]))
            check(task, o)
            source_check(m, task, s, o)
            self.assertEqual(o.route, "snapshot")

    def test_alias_and_explicit_negative_require_checked_snapshot(self):
        m = SemanticSignature(S_t={"object": None})
        _signal(m)
        s = IncrementalSession(m)
        t = case("t", "", "a:site b:site", "seen a, arrived a, link a b", "seen b", 1)
        r = s.load(t)
        s.plan(r)
        r = s.apply(r, remove=atoms("arrived a"))
        o = s.plan(r)
        check(t, o)
        self.assertEqual(o.route, "snapshot")
        r = s.apply(r, add=atoms("!cut a b"))
        check(t, s.plan(r))
        with self.assertRaises(ValueError):
            s.apply(r, add=atoms("cut a b"))

    def test_invariant_and_derived_facts(self):
        m = SemanticSignature(S_t={"object": None, "agent": "object", "item": "object"})
        for name, params in (("hand_free", "agent"), ("holding", "agent item"),
                             ("reachable", "agent object")):
            _pred(m, name, params)
        t = case("hand", "", "a:agent x:item y:item", "", "hand_free a", 0)
        s = IncrementalSession(m)
        r = s.load(t)
        check(t, s.plan(r))
        r = s.apply(r, add=atoms("holding a x"), goal=atoms("reachable a x, !hand_free a"))
        o = s.plan(r)
        self.assertEqual((o.route, o.result.status), ("snapshot", "verified"))
        self.assertTrue(s._engine.reference.full_replay)
        with self.assertRaises(ValueError):
            s.apply(r, add=atoms("holding a y"))
        self.assertEqual(s.plan(r).result.status, "verified")

    def test_source_handles_dynamic_guard_and_free_parameters(self):
        m = SemanticSignature(S_t={"object": None, "tool": "object"})
        _signal(m)
        _action(m, "repair", "x:site y:site t:tool", "link x y", "!cut x y")
        s = IncrementalSession(m)
        t = case("t", "", "a:site b:site p:tool q:tool", "seen a, link a b, cut a b", "arrived b", 2)
        o = s.plan(s.load(t))
        check(t, o)
        source_check(m, t, s, o)

    def test_source_projection_does_not_ignore_guards(self):
        m = SemanticSignature(S_t={"object": None})
        _signal(m)
        s = IncrementalSession(m)
        t = case("t", "", "a:site b:site", "seen a, link a b, cut a b", "arrived b", None)
        r = s.load(t)
        check(t, s.plan(r))
        s._engine.planning.initial.remove(("cut", ("a", "b")))
        o = s.plan(r)
        self.assertEqual((o.result.status, o.primary_failure), ("rejected", "rejected"))

    def test_interrupted_index_update_invalidates_both_views(self):
        m, rows = stream("signal", 10, 3)
        s = IncrementalSession(m)
        first = s.load(rows[0].task)
        s.plan(first)
        second = s.apply(first, **rows[1].update)
        with patch.object(s._engine.reference.world, "update", side_effect=ValueError("interrupted")):
            self.assertEqual(s.plan(second).result.status, "invalid")
        self.assertIsNone(s._engine.planning)
        o = s.plan(second)
        check(rows[1].expected(), o)
        self.assertEqual(o.route, "gap")

    def test_limits_remain_unknown(self):
        m, rows = stream("signal", 10, 3)
        s = IncrementalSession(m)
        r = s.load(rows[0].task)
        for key, expected in (("verification_limit", "verification_limit"),
                              ("instance_limit", "instance_limit"), ("max_depth", "depth_limit"),
                              ("nodes_limit", "binding_limit"), ("timeout_ms", "timeout")):
            self.assertEqual(s.plan(r, **{key: 0}).result.status, expected)
        check(rows[0].expected(), s.plan(r))

    def test_faults_and_recovery(self):
        a, b = faults()
        self.assertEqual((a["first"], a["returned"]), ("false_negative", 7))
        self.assertEqual((b["minimum"], b["returned"]), (2, 5))
        self.assertEqual(recovery("signal", 3)["rejected"], 5)
