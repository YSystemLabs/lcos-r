"""Short branch certificates are specific to an action schema, task and goal."""
from unittest import TestCase

from src.core import SemanticSignature
from src.experiment.p1 import check
from src.experiment.p1_cases import atoms, case
from src.experiment.reach_cases import BUDGETS, guarded
from src.experiment.terminal_cases import BLOCKS, stream
from src.experiment.transfer_cases import _action, _pred
from src.rewrite.reachability import ReachabilitySession


def alternate():
    m = SemanticSignature(S_t={"object": None, "pin": "object"})
    _pred(m, "lit", "pin")
    _pred(m, "output", "pin")
    _pred(m, "wire", "pin pin")
    m.aliases["output"] = "lit"
    # Reverse relation columns and move the necessary edge to a guard.
    _action(m, "send", "u:pin v:pin", "lit u", "lit v", "wire v u")
    return m


def forced(m, **kwargs):
    s = ReachabilitySession(m, "terminal", **kwargs)
    s._engine.probe = s._engine._support.probe = False
    return s


class TerminalTests(TestCase):
    def test_goal_only_reversal_including_negative_and_alias(self):
        m = alternate()
        s = forced(m)
        t = case("wire", "", "a:pin b:pin c:pin", "lit a, wire b a", "output c", None)
        r = s.load(t)
        initial = s.plan(r)
        self.assertEqual((initial.terminal_skips, initial.source_terminal_skips), (1, 1))
        self.assertEqual(initial.result.status, "unsolvable")
        for goal, answer in (("output b", 1), ("output c", None), ("!lit b, lit c", None)):
            r = s.apply(r, goal=atoms(goal))
            o = s.plan(r)
            check(case("wire", "", "a:pin b:pin c:pin", "lit a, wire b a", goal, answer), o)
            if goal != "output c":
                self.assertEqual((o.terminal_skips, o.source_terminal_skips), (0, 0))
                self.assertIn(("lit", ("b",)), s._engine.forward.parents)
                self.assertIn(("lit", ("b",)), s._engine._support.reached)

    def test_first_continuation_must_restore_intermediate_step(self):
        s = forced(alternate())
        t = case("wire", "", "a:pin b:pin c:pin", "lit a, wire b a", "output c", None)
        r = s.load(t)
        check(t, s.plan(r))
        r = s.apply(r, add=atoms("wire c b"))
        o = s.plan(r)
        self.assertEqual((o.forward_mode, o.source_forward_mode), ("rebuild", "rebuild"))
        self.assertEqual((o.result.plan, o.proof_status), (("send(a, b)", "send(b, c)"), "minimum_proved"))
        r = s.apply(r, remove=atoms("wire c b"))
        check(t, s.plan(r))
        r = s.apply(r, add=atoms("wire c b"))
        self.assertEqual(len(s.plan(r).result.plan), 2)

    def test_two_unrelated_steps_are_outside_one_hop(self):
        s = forced(alternate())
        t = case("wire", "", "a:pin b:pin c:pin g:pin", "lit a, wire b a, wire c b", "lit g", None)
        o = s.plan(s.load(t))
        check(t, o)
        self.assertEqual((o.terminal_skips, o.source_terminal_skips), (0, 0))
        self.assertIn(("lit", ("c",)), s._engine._support.reached)

    def test_other_consumers_and_dynamic_writers_disable_specialization(self):
        m, rows = guarded()
        s = forced(m)
        self.assertIsNone(s._engine.forward.pattern)
        self.assertIsNone(s._engine._support.pattern)
        for row in rows:
            check(row.expected(), s.plan(s.load(row.task), **BUDGETS))
        m = alternate()
        _pred(m, "finished", "pin")
        _action(m, "use", "x:pin", "lit x", "finished x")
        s = forced(m)
        t = case("consume", "", "a:pin b:pin", "lit a, wire b a", "finished b", 2)
        o = s.plan(s.load(t))
        check(t, o)
        self.assertEqual((o.terminal_rows, o.source_terminal_rows), (0, 0))

    def test_cap_disposes_of_the_unfinished_prefix(self):
        s = forced(alternate(), forward_limit=1)
        t = case("wire", "", "a:pin b:pin c:pin", "lit a, wire b a, wire c b", "output c", 2)
        o = s.plan(s.load(t))
        check(t, o)
        self.assertEqual((o.forward_mode, o.source_forward_mode), ("bypass", "bypass"))
        self.assertIsNone(s._engine.forward.version)
        self.assertIsNone(s._engine._support.version)

    def test_initial_975_rule_boundary(self):
        for family, skipped in (("fan_in", 16), ("fan_out", 1)):
            m, rows = stream(family, 1201, BLOCKS[0][0])
            for mode, k in (("trigger", 975), ("terminal", 7)):
                s = ReachabilitySession(m, mode)
                o = s.plan(s.load(rows[0].task), **BUDGETS)
                check(rows[0].expected(), o)
                self.assertEqual((o.kept, o.proof_rules), (k, k))
                self.assertLessEqual(max(o.forward_checks, o.source_forward_checks), 64)
                if mode == "terminal":
                    self.assertEqual((o.terminal_skips, o.source_terminal_skips), (skipped, skipped))
