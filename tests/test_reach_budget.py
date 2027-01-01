"""A propagation budget can change cost and rule counts, never proof semantics."""
from unittest import TestCase

from src.core import SemanticSignature
from src.core.task_stream import StaleRevision
from src.experiment.p1 import check
from src.experiment.p1_cases import case
from src.experiment.reach_budget_cases import PROPAGATION_CAP, inputs
from src.experiment.reach_cases import BUDGETS
from src.experiment.transfer_cases import _action, _pred
from src.rewrite.reachability import ReachabilitySession


class ReachBudgetTests(TestCase):
    def test_observable_boundary_and_partial_work_discarded(self):
        for f, k, mode in (("pins16", 16, "backward"), ("pins17", 17, "bypass"),
                           ("pins64", 64, "bypass"), ("many", 126, "bypass")):
            with self.subTest(f=f):
                m, rows = inputs(f, 192, 5903)
                s = ReachabilitySession(m, "bounded")
                o = s.plan(s.load(rows[1].task), **BUDGETS)
                check(rows[1].expected(), o)
                self.assertEqual((o.forward_mode, o.source_forward_mode), (mode, mode))
                work = 0 if mode == "backward" else PROPAGATION_CAP
                self.assertEqual((o.forward_checks, o.source_forward_checks), (work, work))
                self.assertEqual((o.kept, o.proof_rules), (k, k))
                self.assertIsNone(s._engine.forward.version)
                self.assertIsNone(s._engine._support.version)

    def test_seed_views_follow_only_committed_seeds(self):
        m, rows = inputs("mixed", 192, 6073)
        s = ReachabilitySession(m, "bounded")
        for i, frame in enumerate(rows):
            r = s.apply(r, **frame.update) if i else s.load(frame.task)
            o = s.plan(r, **BUDGETS)
            check(frame.expected(), o)
            expected = {(p.name, tuple(p.args)) for p in frame.task["init"] if p.name == "seen"}
            a, b = s._engine.planning.seeds, s._engine.reference.world.seeds
            self.assertIsNot(a, b)
            self.assertEqual(a, expected)
            self.assertEqual(b, expected)
            if frame.label == "awaken":
                self.assertEqual((o.forward_mode, o.source_forward_mode), ("bypass", "bypass"))
            if frame.label == "unblock":
                self.assertEqual((o.kept, o.proof_rules), (7, 7))
        old = r
        r = s.load(rows[0].task)
        with self.assertRaises(StaleRevision):
            s.plan(old)
        check(rows[0].expected(), s.plan(r))
        for i in (1, 2):
            r = s.apply(r, **rows[i].update)
        o = s.plan(r)
        self.assertEqual((o.route, o.kept, o.proof_rules), ("gap", 7, 7))

    def test_damaged_planner_seed_index_cannot_hide_shortcut(self):
        m, rows = inputs("dormant", 48, 6203)
        s = ReachabilitySession(m, "bounded")
        r = s.load(rows[5].task)
        check(rows[5].expected(), s.plan(r, **BUDGETS))
        s._engine.forward.reset()
        s._engine.planning.seeds.clear()
        self.assertTrue(s._engine.reference.world.seeds)
        o = s.plan(r, **BUDGETS)
        check(rows[5].expected(), o, recovery=True)
        self.assertEqual(o.primary_failure, "false_negative")
        self.assertEqual(s.plan(r, **BUDGETS).route, "snapshot")

    def test_asymmetric_cutoff_and_smaller_caller_limits(self):
        for adds, deletes, modes in ((1, 32, ("backward", "bypass")),
                                     (17, 0, ("bypass", "backward"))):
            m = SemanticSignature(S_t={"object": None})
            _pred(m, "done", "")
            for i in range(adds + deletes):
                _action(m, f"move{i}", "", "", "done" if i < adds else "!done")
            t = case("stop_independently", "", "", "", "done", 1)
            s = ReachabilitySession(m, "bounded", forward_limit=1)
            o = s.plan(s.load(t))
            check(t, o)
            self.assertEqual((o.forward_mode, o.source_forward_mode), modes)
            self.assertEqual(max(o.forward_checks, o.source_forward_checks), 1)
            self.assertEqual(o.proof_status, "minimum_proved")
