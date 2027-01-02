"""A local start filter must neither lose a legal proof nor equate a hint with a fact."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from src.core import SemanticSignature
from src.core.task_stream import StaleRevision
from src.experiment.p1 import check
from src.experiment.p1_cases import atoms, case
from src.experiment.reach_audit import inspect
from src.experiment.reach_cases import BUDGETS, guarded
from src.experiment.transfer_cases import _action, _pred
from src.experiment.trigger_audit import compare, faults, force_saturation
from src.experiment.trigger_cases import SEEDS, gated, pulse, workload
from src.rewrite.reachability import ReachabilitySession


class TriggerIndexTests(TestCase):
    def test_previous_many_counterexample(self):
        m, rows = workload("many", 1000, SEEDS[0])
        for mode, size in (("bounded", 934), ("rescan", 7), ("trigger", 7)):
            s = ReachabilitySession(m, mode)
            r = s.load(rows[0].task)
            check(rows[0].expected(), s.plan(r, **BUDGETS))
            o = s.plan(s.apply(r, **rows[1].update), **BUDGETS)
            check(rows[1].expected(), o)
            self.assertEqual((o.kept, o.proof_rules), (size, size))
            if mode == "trigger":
                self.assertEqual((o.starts, o.source_starts), (1, 1))
                self.assertEqual((o.trigger_reviewed, o.source_trigger_reviewed), (0, 0))

    def test_first_last_and_second_edge(self):
        m, rows = pulse(256, SEEDS[0], 192)
        s = ReachabilitySession(m, "trigger")
        for i, row in enumerate(rows):
            r = s.apply(r, **row.update) if i else s.load(row.task)
            o = s.plan(r, **BUDGETS)
            compare(s, m, row, o, "pulse")
            self.assertEqual((o.starts, o.source_starts), (1, 1) if row.length is None else (2, 2))
            if i:
                self.assertLessEqual(max(o.trigger_reviewed, o.source_trigger_reviewed), 1)
        repeat = s.plan(r, **BUDGETS)
        self.assertEqual((repeat.trigger_reviewed, repeat.source_trigger_reviewed), (0, 0))

    def test_repeated_parameter_static_join_and_negative_guard(self):
        m, rows = gated(125, SEEDS[1])
        s = ReachabilitySession(m, "trigger")
        for i, row in enumerate(rows):
            r = s.apply(r, **row.update) if i else s.load(row.task)
            o = s.plan(r, **BUDGETS)
            compare(s, m, row, o, "gated")
            self.assertEqual((o.starts, o.source_starts), (int(row.length is not None),) * 2)

    def test_shared_input_energy_cannot_reach_two_cells(self):
        m, _ = gated(125, SEEDS[1])
        t = case("mutual", "", "a:cell b:cell c:cell",
                 "energy a, lane a b, lane a c, permit a b, permit a c, test a a",
                 "energy b, energy c", None)
        s = force_saturation(m)
        r = s.load(t)
        o = s.plan(r)
        inspect(s, r, m, t, o)
        self.assertEqual(o.proof_status, "support_proved")
        self.assertEqual(o.starts, 1)
        self.assertEqual(o.forward_facts, 3)

    def test_creation_and_repair_are_not_static_requirements(self):
        m, frames = guarded()
        s = force_saturation(m)
        for i, row in enumerate(frames):
            r = s.apply(r, **row.update) if i else s.load(row.task)
            o = s.plan(r, **BUDGETS)
            inspect(s, r, m, row.expected(), o)
            self.assertIn(("seen", ("a",)), s._engine.planning.starts)
            if row.label == "enable":
                self.assertIn("repair(a, b)", o.result.plan)
                self.assertIn("bridge(a, b)", o.result.plan)

    def test_inert_fact_still_satisfies_goal_and_delete_only_action(self):
        m = SemanticSignature(S_t={"object": None})
        _pred(m, "live", "object")
        _pred(m, "key", "object")
        _action(m, "start", "x:object", "key x", "live x")
        _action(m, "stop", "x:object", "live x", "!live x")
        s = force_saturation(m)
        for goal, length in (("live a", 0), ("!live a", 1)):
            t = case("direct", "", "a:object", "live a", goal, length)
            r = s.load(t)
            o = s.plan(r)
            inspect(s, r, m, t, o)
            self.assertEqual((o.starts, o.source_starts), (0, 0))

    def test_aliased_multi_argument_seed_and_reordered_watcher(self):
        m = SemanticSignature(S_t={"object": None, "unit": "object"})
        for p in ("token", "visible", "edge"):
            _pred(m, p, "unit unit")
        m.aliases["visible"] = "token"
        _action(m, "replace", "x:unit y:unit", "visible x y, edge y x", "token y x")
        s = force_saturation(m)
        t = case("multiple", "", "a:unit b:unit", "token a b", "visible b a", None)
        r = s.load(t)
        inspect(s, r, m, t, s.plan(r))
        for change, n in ((dict(add=atoms("edge b a")), 1), (dict(remove=atoms("edge b a")), None)):
            r = s.apply(r, **change)
            t = case("multiple", "", "a:unit b:unit", "token a b" + (", edge b a" if n else ""),
                     "visible b a", n)
            o = s.plan(r)
            inspect(s, r, m, t, o)
            self.assertEqual(o.starts, int(n is not None))

    def test_partial_seed_key_and_alternate_consumer_are_conservative(self):
        m = SemanticSignature(S_t={"object": None})
        for p in ("open_edge", "pair"):
            _pred(m, p, "object object")
        _pred(m, "gate", "object")
        _action(m, "turn", "x:object y:object", "pair x y, open_edge x y", "pair y x")
        _action(m, "flip", "x:object y:object", "pair x y, gate y", "pair y x")
        s = force_saturation(m)
        t = case("pair", "", "a:object b:object", "pair a b", "pair b a", None)
        r = s.load(t)
        o = s.plan(r)
        self.assertEqual((o.starts, o.source_starts), (1, 1))
        r = s.apply(r, add=atoms("gate b"))
        t = case("pair", "", "a:object b:object", "pair a b, gate b", "pair b a", 1)
        inspect(s, r, m, t, s.plan(r))

    def test_negative_static_condition_on_newly_added_seed(self):
        m, rows = pulse(64, SEEDS[1], 12)
        s = force_saturation(m)
        for i, row in enumerate(rows):
            r = s.apply(r, **row.update) if i else s.load(row.task)
            inspect(s, r, m, row.expected(), s.plan(r, **BUDGETS))

    def test_wide_masked_row_is_retained_and_becomes_usable(self):
        m, _ = pulse(48, SEEDS[0], 12)
        objects = "a:site " + " ".join(f"v{i}:site" for i in range(17))
        init = "seen a, " + ", ".join(f"link a v{i}, cut a v{i}" for i in range(17))
        s = force_saturation(m)
        t = case("wide", "", objects, init, "arrived v16", None)
        r = s.load(t)
        o = s.plan(r)
        inspect(s, r, m, t, o)
        self.assertEqual((o.trigger_overflow, o.source_trigger_overflow), (1, 1))
        self.assertEqual((o.starts, o.source_starts), (1, 1))
        r = s.apply(r, remove=atoms("cut a v16"))
        t = case("wide", "", objects, init.replace(", cut a v16", ""), "arrived v16", 1)
        inspect(s, r, m, t, s.plan(r))

    def test_gap_invalidates_both_indexes_and_failure_is_atomic(self):
        m, rows = pulse(80, SEEDS[2], 32)
        s = ReachabilitySession(m, "trigger")
        initial = deepcopy(rows[0].task)
        r = s.load(initial)
        initial["init"].clear()
        check(rows[0].expected(), s.plan(r))
        old = r
        for i in (1, 2):
            r = s.apply(r, **rows[i].update)
        with self.assertRaises(StaleRevision):
            s.plan(old)
        o = s.plan(r)
        self.assertEqual((o.route, o.trigger_reviewed, o.source_trigger_reviewed), ("gap", 33, 33))
        r = s.apply(r, **rows[3].update)
        with patch.object(s._engine.source_triggers, "update", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                s.plan(r)
        self.assertIsNone(s._engine.planning)
        self.assertIsNone(s._engine.reference)
        check(rows[3].expected(), s.plan(r))
        s.invalidate()
        with self.assertRaises(StaleRevision):
            s.plan(r)

    def test_corrupt_planning_index_is_vetoed_by_independent_source(self):
        self.assertEqual([x["veto"] for x in faults()], ["false_negative", "nonminimal"])

    def test_partial_saturation_and_partial_proof(self):
        m, rows = pulse(80, SEEDS[2], 32)
        s = ReachabilitySession(m, "trigger", forward_limit=0)
        r = s.load(rows[1].task)
        o = s.plan(r)
        check(rows[1].expected(), o)
        self.assertEqual((o.forward_mode, o.source_forward_mode), ("bypass", "bypass"))
        for key, status in (("instance_limit", "instance_limit"), ("timeout_ms", "timeout"),
                            ("verification_limit", "verification_limit")):
            self.assertEqual(s.plan(r, **{key: 0}).result.status, status)

    def test_unrelated_row_crossing_16_cannot_change_a_point_lookup(self):
        # In a partial column, a new unrelated row once made rescan report
        # overflow while the incremental index still excluded the same seed.
        for repeated in (False, True):
            with self.subTest(repeated=repeated):
                m = SemanticSignature(S_t={"object": None})
                _pred(m, "token", "object" if repeated else "object object")
                _pred(m, "edge", "object object")
                if repeated:
                    _action(m, "flip", "x:object y:object", "token x, edge x x", "token y")
                    initial, target, y = "token a", "token b", "a"
                else:
                    _action(m, "flip", "x:object y:object", "token x y, edge x y", "token y x")
                    initial, target, y = "token a b", "token b a", "b"
                objects = "a:object b:object " + " ".join(f"z{i}:object" for i in range(17))
                facts = [initial] + [f"edge a z{i}" for i in range(16)] + [f"edge z{i} {y}" for i in range(17)]
                t = case("columns", "", objects, ", ".join(facts), target, None)
                for mode in ("trigger", "rescan"):
                    s = ReachabilitySession(m, mode)
                    r = s.load(t)
                    check(t, s.plan(r))
                    for edit, expected in (("edge a z16", 0), (f"edge a {y}", 1)):
                        r = s.apply(r, add=atoms(edit))
                        o = s.plan(r)
                        self.assertEqual((o.starts, o.source_starts), (expected, expected))
                        self.assertEqual(o.result.status, "verified" if expected else "unsolvable")

    def test_repeated_partial_key_observes_overflow_and_retraction(self):
        m = SemanticSignature(S_t={"object": None})
        _pred(m, "token", "object")
        _pred(m, "edge", "object object object")
        _action(m, "move", "x:object y:object", "token x, edge x x y", "token y")
        names = "a:object b:object " + " ".join(f"z{i}:object" for i in range(17))
        facts = "token a, " + ", ".join(f"edge a b z{i}" for i in range(16))
        t = case("partial", "", names, facts, "token b", None)
        for mode in ("trigger", "rescan"):
            s = ReachabilitySession(m, mode)
            r = s.load(t)
            check(t, s.plan(r))
            extra = atoms("edge a b z16")
            for edits, expected in ((dict(add=extra), 1), (dict(remove=extra), 0)):
                r = s.apply(r, **edits)
                o = s.plan(r)
                check(t, o)
                self.assertEqual((o.starts, o.source_starts), (expected, expected))
                self.assertEqual((o.trigger_overflow, o.source_trigger_overflow), (expected, expected))
