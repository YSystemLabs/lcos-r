"""P2 certificate soundness, scope, budget and regressions."""
from dataclasses import replace
import unittest
from unittest.mock import patch

from src.core import Predicate
from src.core.local_proof import Inconclusive, Meter, check_certificate
from src.core.reference import Interpreter
from src.core.search import Result
from src.experiment.p1 import check
from src.experiment.p1_cases import case
from src.experiment.p15 import source_model
from src.experiment.p15_cases import grow
from src.experiment.p2 import DamageFirst
from src.experiment.p2_audit import compare, fault_trials
from src.experiment.p2_cases import switches, workload, worlds
from src.rewrite.locality import LocalSession
from src.rewrite.proof import ProofSession


class LocalAbsence(unittest.TestCase):
    def test_exhaustive_switch_truth_table(self):
        model = switches()
        full, subject = LocalSession(model, "indexed"), ProofSession(model)
        totals = [0, 0, 0]
        for t in worlds():
            with self.subTest(t["name"]):
                original, new = full.plan(t), subject.plan(t)
                compare(t, original, new)
                totals[0] += 1
                totals[1] += new.proof_status == "certified"
                totals[2] += t.get("expected_length") == 0
        self.assertEqual(totals, [312, 132, 84])

    def test_all_faults_rejected_and_retried(self):
        rows = fault_trials()
        self.assertEqual(len(rows), 21)
        self.assertEqual(sum(r["first"] == "false_negative" for r in rows), 8)
        self.assertIn("missing_successor", {r["rejected"] for r in rows})

    def test_budget_is_shared_and_no_automatic_escalation(self):
        m, tasks = workload("permit", 0)
        s = ProofSession(m)
        for limit in range(26):
            obs = s.plan(tasks[0], verification_limit=limit)
            self.assertLessEqual(obs.build_checks + obs.proof_checks + obs.dfs_checks, limit)
            if limit < 7:  # Full DFS needs 4 and local has used floor(limit/2).
                self.assertEqual(obs.result.status, "verification_limit")
                self.assertEqual(obs.proof_status, "proof_budget")
            else:
                check(tasks[0], obs)
        o = s.plan(tasks[0], verification_limit=24)
        self.assertEqual((o.build_checks, o.proof_checks, o.dfs_checks), (6, 6, 0))

    def test_shortcuts_do_not_bypass_replay_or_hide_caps(self):
        m, tasks = workload("permit", 4)
        s = ProofSession(m)
        with patch.object(s, "_propose", side_effect=AssertionError("unexpected proof")):
            with patch.object(Interpreter, "replay", autospec=True, side_effect=Interpreter.replay) as replay:
                check(tasks[2], s.plan(tasks[2]))
                self.assertEqual(replay.call_count, 1)
            for kwargs, status in (({"max_depth": 0}, "depth_limit"),
                                   ({"nodes_limit": 0}, "binding_limit"),
                                   ({"instance_limit": 0}, "instance_limit"),
                                   ({"timeout_ms": 0}, "timeout")):
                self.assertEqual(s.plan(tasks[0], **kwargs).result.status, status)
            self.assertEqual(s.plan(dict(tasks[0], objects={})).result.status, "invalid")

    def test_projection_must_include_guard_and_delete_support(self):
        m, tasks = workload("seal", 0)
        s = ProofSession(m)
        ref, problem = s._prepare(tasks[0])
        p = s._propose(problem, Meter(500))
        atom = ("alarm", ("obj",))
        self.assertIn(atom, p.facts)
        self.assertIn(("sealed", ("obj",)), p.negative)
        dropped = replace(p, facts=p.facts - {atom}, states=frozenset(v - {atom} for v in p.states))
        with self.assertRaisesRegex(Inconclusive, "missing_dependency"):
            check_certificate(ref.interpreter(), s._version, dropped, Meter(500))

    def test_tamper_complement_in_exported_problem(self):
        m, tasks = workload("permit", 0)
        s = ProofSession(m)
        _, problem = s._prepare(tasks[0])
        bad = (problem[0], problem[1] - {("absent_blocked", ("obj",))}, *problem[2:])
        with self.assertRaisesRegex(Inconclusive, "bad_complement"):
            s._propose(bad, Meter(500))

    def test_untrusted_search_exhaustion_with_no_certificate(self):
        m, tasks = workload("chain", 0)
        s = ProofSession(m)
        with patch("src.rewrite.planner.search_grounded", return_value=Result("exhausted")):
            o = s.plan(tasks[2])
            self.assertEqual(o.proof_status, "relaxed_goal")
            self.assertEqual(o.result.status, "false_negative")
            self.assertEqual(o.primary_failure, "false_negative")

    def test_reject_malformed_and_do_not_reuse_on_next_call(self):
        m, tasks = workload("exclusive", 4)
        s = ProofSession(m)
        with patch.object(s, "_propose", return_value=None):
            o = s.plan(tasks[0])
            self.assertEqual(o.proof_status, "malformed")
            self.assertGreater(o.dfs_checks, 0)
            check(tasks[0], o)
        self.assertEqual(s.plan(tasks[0]).proof_status, "certified")
        t = dict(tasks[0], goal=[Predicate("port", ["obj"])])
        self.assertEqual(s.plan(t).result.status, "verified")

    def test_failed_proof_needs_enough_budget_for_fallback(self):
        m, tasks = workload("exclusive", 8)
        o = DamageFirst(m).plan(tasks[0], verification_limit=500)
        self.assertEqual(o.proof_status, "missing_start")
        self.assertEqual(o.result.status, "verification_limit")
        self.assertEqual(o.dfs_checks + o.proof_checks + o.build_checks, 500)

    def test_side_device_regression(self):
        m, _ = source_model()
        s = ProofSession(grow(m, 12, False))
        t = case("side", "", "r:agent target:oven side:kettle",
                 "reachable r side", "powered_on target", None)
        o = s.plan(t)
        check(t, o)
        self.assertEqual((o.proof_states, o.build_checks, o.proof_checks, o.dfs_checks), (1, 27, 27, 0))
        t["init"].append(Predicate("reachable", ["r", "target"]))
        self.assertEqual(s.plan(t).result.status, "verified")
