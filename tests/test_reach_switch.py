"""Independent path choice, accounting, and loss of the previous forward version."""
from unittest import TestCase

from src.core import SemanticSignature
from src.core.task_stream import StaleRevision
from src.experiment.p1 import check
from src.experiment.p1_cases import case
from src.experiment.reach_cases import BUDGETS, sequence
from src.experiment.reach_switch_cases import workload
from src.experiment.transfer_cases import _action, _pred
from src.rewrite.reachability import ReachabilitySession


class ReachSwitchTests(TestCase):
    def test_mixed_stream_can_stop_and_restart(self):
        m, rows = workload("mixed", 80, 4783)
        s = ReachabilitySession(m, "auto")
        for i, row in enumerate(rows):
            rev = s.apply(rev, **row.update) if i else s.load(row.task)
            o = s.plan(rev, **BUDGETS)
            check(row.expected(), o)
            self.assertIn(o.proof_status, ("support_proved", "minimum_proved"))
            if row.label in ("isolate", "blocked_switch"):
                self.assertEqual((o.forward_mode, o.source_forward_mode), ("backward", "backward"))
                self.assertIsNone(s._engine.forward.version)
                self.assertIsNone(s._engine._support.version)
            if row.label in ("switch", "unblock"):
                self.assertEqual((o.forward_mode, o.source_forward_mode), ("rebuild", "rebuild"))
                self.assertEqual((o.kept, o.proof_rules), (7, 7))
            if row.label == "alternate":
                self.assertEqual((o.forward_mode, o.source_forward_mode), ("delta", "rebuild"))
                self.assertEqual(len(o.result.plan), 2)

    def test_each_side_chooses_for_itself(self):
        # A signed positive demand ignores delete writers. The source must cover both signs.
        for adds, deletes, planner, source in ((1, 32, "backward", "rebuild"),
                                               (17, 0, "rebuild", "backward"),
                                               (16, 16, "backward", "backward")):
            with self.subTest(adds=adds, deletes=deletes):
                m = SemanticSignature(S_t={"object": None})
                _pred(m, "done", "")
                for i in range(adds + deletes):
                    _action(m, f"move{i}", "", "", "done" if i < adds else "!done")
                task = case("two_choices", "", "", "", "done", 1)
                s = ReachabilitySession(m, "auto")
                o = s.plan(s.load(task), **BUDGETS)
                check(task, o)
                self.assertEqual((o.forward_mode, o.source_forward_mode), (planner, source))
                self.assertEqual(o.proof_status, "minimum_proved")
                self.assertEqual(o.proof_rules, adds + deletes)

    def test_no_unneeded_forward_scan(self):
        m, rows = sequence("outgoing", 80, 4933)
        s = ReachabilitySession(m, "auto", forward_limit=0)
        for i, row in enumerate(rows):
            rev = s.apply(rev, **row.update) if i else s.load(row.task)
            o = s.plan(rev, **BUDGETS)
            check(row.expected(), o)
            self.assertEqual((o.forward_mode, o.source_forward_mode), ("backward", "backward"))
            self.assertEqual((o.forward_checks, o.source_forward_checks), (0, 0))
            self.assertEqual((o.probe_generated, o.probe_checks), (o.generated, o.build_checks))

    def test_aborted_probes_still_consume_budget(self):
        m, rows = sequence("dormant", 80, 4933)
        s = ReachabilitySession(m, "auto")
        rev = s.load(rows[1].task)
        for budget in (0, 16, 20, 23):
            o = s.plan(rev, instance_limit=budget)
            self.assertEqual((o.result.status, o.generated), ("instance_limit", budget))
            self.assertEqual(o.probe_generated, min(16, budget))
        for budget in (0, 16, 32):
            o = s.plan(rev, verification_limit=budget)
            self.assertEqual(o.result.status, "verification_limit")
            self.assertLessEqual(o.probe_checks, o.build_checks)
            self.assertLessEqual(o.build_checks + o.proof_checks + o.dfs_checks, budget)
        o = s.plan(rev, instance_limit=24)
        check(rows[1].expected(), o)
        self.assertEqual((o.probe_generated, o.probe_checks), (16, 32))
        self.assertEqual((o.generated, o.kept, o.proof_rules), (24, 7, 7))

    def test_stale_token_gap_and_forward_cutoff(self):
        m, rows = sequence("ring", 80, 4933)
        s = ReachabilitySession(m, "auto", forward_limit=1)
        old = rev = s.load(rows[1].task)
        check(rows[1].expected(), s.plan(old))
        for i in (2, 3):
            rev = s.apply(rev, **rows[i].update)
        with self.assertRaises(StaleRevision):
            s.plan(old)
        o = s.plan(rev, **BUDGETS)
        check(rows[3].expected(), o)
        self.assertEqual((o.route, o.forward_mode, o.source_forward_mode), ("gap", "bypass", "bypass"))
        self.assertEqual(o.proof_status, "minimum_proved")
        self.assertGreater(o.proof_rules, 16)
        s.invalidate()
        with self.assertRaises(StaleRevision):
            s.plan(rev)
