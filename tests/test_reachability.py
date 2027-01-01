"""Forward relevance must be an upper bound, even after losing the only proof of a cycle."""
from copy import deepcopy
from unittest import TestCase

from src.core import SemanticSignature
from src.core.task_stream import StaleRevision
from src.experiment.p1 import check
from src.experiment.p1_cases import atoms, case
from src.experiment.reach_audit import faults, inspect
from src.experiment.reach_cases import BUDGETS, guarded, sequence
from src.experiment.transfer_cases import _action, _pred
from src.rewrite.reachability import ReachabilitySession


class ReachabilityTests(TestCase):
    def test_exact_boundary_and_source_ablation(self):
        m, rows = sequence("dormant", 1000, 3691)
        for mode, kept, rules in (("plan_only", 7, 998), ("source_only", 998, 7),
                                  ("rebuild", 7, 7), ("delta", 7, 7)):
            with self.subTest(mode=mode):
                s = ReachabilitySession(m, mode)
                r = s.load(rows[0].task)
                check(rows[0].expected(), s.plan(r, **BUDGETS))
                o = s.plan(s.apply(r, **rows[1].update), **BUDGETS)
                check(rows[1].expected(), o)
                self.assertEqual((o.kept, o.proof_rules), (kept, rules))
                self.assertEqual(o.proof_checks, 8 * rules)

    def test_ring_loses_seed_and_recovers_alternative(self):
        m, rows = sequence("ring", 100, 3851)
        s = ReachabilitySession(m)
        for i, row in enumerate(rows):
            r = s.apply(r, **row.update) if i else s.load(row.task)
            o = s.plan(r, **BUDGETS)
            check(row.expected(), o)
            self.assertEqual(o.forward_facts, o.source_forward_facts)
            if row.label in ("cut_only_source", "lose_entry", "lose_seed"):
                self.assertEqual((o.forward_facts, o.forward_removed, o.kept), (8, 91, 7))
                self.assertEqual(o.source_forward_mode, "rebuild")
            if row.label == "other_source":
                self.assertEqual(o.forward_facts, 99)
                self.assertEqual(len(o.result.plan), 2)

    def test_created_precondition_and_deletable_negative_guard(self):
        m, rows = guarded()
        for mode in ("delta", "rebuild"):
            s = ReachabilitySession(m, mode)
            for i, row in enumerate(rows):
                r = s.apply(r, **row.update) if i else s.load(row.task)
                o = s.plan(r, **BUDGETS)
                inspect(s, r, m, row.expected(), o)
                if row.label == "enable":
                    self.assertEqual(len(o.result.plan), 5)
                    self.assertIn("repair(a, b)", o.result.plan)

    def test_batch_changes_static_negative_and_alternative_witness(self):
        m, rows = sequence("dormant", 10, 3851)
        t = case("t", "", "a:site b:site c:site d:site",
                 "seen a, link a b, link b c, link c b, link c d", "arrived d", 3)
        s = ReachabilitySession(m)
        r = s.load(t)
        check(t, s.plan(r))
        for add, remove, length in (("cut a b, link a c", "", 2),
                                    ("cut a c", "", None), ("seen b", "cut a b", 2),
                                    ("cut c d", "seen b", None), ("", "cut c d, cut a c", 2)):
            new, old = atoms(add), atoms(remove)
            r = s.apply(r, add=new, remove=old)
            t = dict(t, init=[p for p in t["init"] if p not in old] + new,
                     expected_length=length, expected_status="unsolvable" if length is None else "verified")
            inspect(s, r, m, t, s.plan(r))

    def test_positive_conjunction_multiple_effects_and_zero_arity(self):
        m = SemanticSignature(S_t={"object": None})
        for name in ("power", "ready", "token", "done", "off"):
            _pred(m, name, "")
        _action(m, "supply", "", "power", "ready, token")
        _action(m, "use", "", "ready, token", "!token, done", "!off")
        s = ReachabilitySession(m)
        t = case("tiny", "", "", "power", "done, !token", 2)
        r = s.load(t)
        inspect(s, r, m, t, s.plan(r))
        r = s.apply(r, add=atoms("off"))
        self.assertEqual(s.plan(r).result.status, "unsolvable")
        r = s.apply(r, remove=atoms("off, power"))
        self.assertEqual(s.plan(r).forward_facts, 0)
        r = s.apply(r, add=atoms("ready, token"))
        self.assertEqual(len(s.plan(r).result.plan), 1)

    def test_duplicate_parameters_unbound_values_and_subtypes(self):
        m = SemanticSignature(S_t={"object": None, "special": "object"})
        _pred(m, "pair", "object object")
        for p in ("ok", "marked", "done"):
            _pred(m, p, "object")
        _action(m, "generate", "x:special y:object", "pair x x, ok x", "marked y")
        _action(m, "finish", "y:object", "marked y", "done y")
        s = ReachabilitySession(m)
        t = case("t", "", "a:special b:object", "pair a b, pair b b, ok a, ok b", "done b", None)
        r = s.load(t)
        inspect(s, r, m, t, s.plan(r))
        r = s.apply(r, add=atoms("pair a a"))
        t = dict(t, init=t["init"] + atoms("pair a a"), expected_status="verified", expected_length=2)
        inspect(s, r, m, t, s.plan(r))

    def test_cutoff_does_not_treat_partial_saturation_as_proof(self):
        m, frames = sequence("ring", 32, 3851)
        for budget in (0, 1, 20):
            s = ReachabilitySession(m, forward_limit=budget)
            r = s.load(frames[3].task)
            o = s.plan(r, **BUDGETS)
            check(frames[3].expected(), o)
            self.assertEqual((o.forward_mode, o.source_forward_mode), ("bypass", "bypass"))
            self.assertIsNone(s._engine.forward.version)
            self.assertIsNone(s._engine._support.version)
            self.assertLessEqual(o.source_forward_checks, o.build_checks)
            self.assertLessEqual(o.forward_checks, budget)
            self.assertEqual(s.plan(r, verification_limit=0).result.status, "verification_limit")

    def test_zero_budget_and_stale_revisions(self):
        m, rows = sequence("ring", 10, 3851)
        s = ReachabilitySession(m)
        first = s.load(rows[0].task)
        check(rows[0].expected(), s.plan(first))
        self.assertEqual(s.plan(first).forward_mode, "repeat")
        second = s.apply(first, **rows[1].update)
        third = s.apply(second, **rows[2].update)
        with self.assertRaises(StaleRevision):
            s.plan(first)
        o = s.plan(third)
        self.assertEqual((o.route, o.forward_mode, o.source_forward_mode), ("gap", "rebuild", "rebuild"))
        current = s.apply(third, **rows[3].update)
        self.assertEqual(s.plan(current, timeout_ms=0).result.status, "timeout")
        check(rows[3].expected(), s.plan(current))
        s.invalidate()
        with self.assertRaises(StaleRevision):
            s.plan(current)
        self.assertEqual(s.plan(s.load(rows[0].task)).forward_facts, 8)

    def test_resource_conflict_is_not_a_positive_certificate(self):
        m, rows = sequence("packing", 32, 3851)
        s = ReachabilitySession(m)
        r = s.load(rows[0].task)
        o = s.plan(r, **BUDGETS)
        goal = rows[0].task["goal"][0]
        self.assertIn(("packed", tuple(goal.args)), s._engine.forward.parents)
        self.assertEqual((o.result.status, o.proof_status), ("unsolvable", "support_proved"))

    def test_cached_forward_facts_cannot_prove_planner_omissions(self):
        self.assertEqual([r["veto"] for r in faults()], ["false_negative", "nonminimal"])

    def test_snapshot_replacement_and_partial_budgets(self):
        m, rows = sequence("ring", 32, 3851)
        s = ReachabilitySession(m)
        t = deepcopy(rows[4].task)
        r = s.load(t)
        t["init"].clear()
        check(rows[4].expected(), s.plan(r))
        for limit, status in (("instance_limit", "instance_limit"), ("nodes_limit", "binding_limit"),
                              ("verification_limit", "verification_limit")):
            self.assertEqual(s.plan(r, **{limit: 0}).result.status, status)
        r = s.load(rows[8].task, hint={})
        self.assertEqual(s.plan(r).forward_facts, 8)
        with self.assertRaises(ValueError):
            ReachabilitySession(m, forward_limit=-1)
        with self.assertRaises(ValueError):
            ReachabilitySession(m, "unknown")
