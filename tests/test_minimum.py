"""An accepted positive plan need not be shortest if the planning view is damaged."""
from unittest import TestCase
from unittest.mock import patch

from src.core import SemanticSignature
from src.core.search import Result
from src.experiment.incremental_audit import drop_shortcut
from src.experiment.incremental_cases import SEEDS, stream
from src.experiment.p1_cases import case
from src.experiment.transfer_cases import _action, _pred
from src.rewrite.incremental import IncrementalSession


class MinimumTests(TestCase):
    def test_shortcut_recovered_from_independent_source(self):
        m, frames = stream("signal", 1000, SEEDS[0])
        solver = IncrementalSession(m, require_shortest=True)
        rev = solver.load(frames[8].task)
        first = solver.plan(rev)
        self.assertEqual(first.proof_status, "minimum_proved")
        drop_shortcut(solver, frames[8], frames[7])
        restored = solver.plan(rev)
        self.assertEqual(restored.primary_failure, "nonminimal")
        self.assertEqual(restored.proof_status, "minimum_repaired")
        self.assertEqual(len(restored.result.plan), 2)
        fresh = solver.plan(rev)
        self.assertEqual((fresh.route, fresh.primary_failure), ("snapshot", ""))
        self.assertEqual(first.result.plan, fresh.result.plan)

    def test_budgets_cover_construction_and_shorter_paths(self):
        m, frames = stream("signal", 10, SEEDS[0])
        solver = IncrementalSession(m, require_shortest=True)
        rev = solver.load(frames[4].task)
        ok = solver.plan(rev)
        total = ok.build_checks + ok.proof_checks
        self.assertGreater(ok.proof_checks, 0)
        for cap in (0, ok.build_checks, total - 1):
            obs = solver.plan(rev, verification_limit=cap)
            self.assertEqual((obs.result.status, obs.result.plan), ("verification_limit", ()))
            self.assertLessEqual(obs.build_checks + obs.proof_checks, cap)
        self.assertEqual(solver.plan(rev, verification_limit=total).proof_status, "minimum_proved")

    def test_illegal_projected_shortcut_cannot_be_delivered(self):
        # Unlocking creates an inconsistent open and closed object. The projection
        # omits that invariant, so the one-step route cannot be used as a witness.
        m = SemanticSignature(S_t={"object": None})
        for n in ("open", "closed", "prepared", "done"):
            _pred(m, n, "object")
        _action(m, "unlock", "x:object", "", "open x, done x")
        _action(m, "prepare", "x:object", "", "prepared x")
        _action(m, "finish", "x:object", "prepared x", "done x")
        task = case("t", "", "a:object", "closed a", "done a", 2)
        solver = IncrementalSession(m, require_shortest=True)
        r = solver.load(task)
        candidate = Result("solved", ("prepare(a)", "finish(a)"))
        with patch("src.rewrite.planner.search_grounded", return_value=candidate):
            obs = solver.plan(r)
        self.assertEqual((obs.result.status, obs.result.plan), ("uncertified", ()))
        self.assertEqual(obs.proof_status, "minimum_inconclusive")

    def test_zero_steps_and_negative_both_still_checked(self):
        m = SemanticSignature(S_t={"object": None})
        _pred(m, "done", "object")
        solver = IncrementalSession(m, require_shortest=True)
        t = case("t", "", "a:object", "done a", "done a", 0)
        r = solver.load(t)
        self.assertEqual(solver.plan(r, verification_limit=0).proof_status, "minimum_proved")
        r = solver.apply(r, remove=t["init"])
        self.assertEqual(solver.plan(r).result.status, "unsolvable")
