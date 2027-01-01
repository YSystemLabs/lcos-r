"""Exploratory proposal generation must not change the semantic acceptance rule."""
from unittest import TestCase
from unittest.mock import patch

from scripts.stress_transfer import rings
from src.core.search import Result
from src.experiment.p1_cases import atoms
from src.experiment.transfer_audit import raw, shadow
from src.rewrite.guided_transfer import GuidedTransferPlanner
from src.rewrite.transfer import partition


class GuidedTransferTests(TestCase):
    def test_symmetric_rings(self):
        for shape in ("split", "isolated"):
            m, old, new = rings(16, shape, 1259)
            p = GuidedTransferPlanner()
            p.update(m)
            p.plan(old, max_depth=40)
            obs = p.plan(new, max_depth=40)
            self.assertEqual(obs.cache_hit, "same")
            self.assertTrue(obs.partial_checks)
            self.assertEqual(obs.proposals, 1)
            self.assertGreater(shadow(p._current, new, obs)[0], 0)

    def test_reject_same_degree_connected_foil(self):
        m, old, _ = rings(12, "split", 421)
        new = dict(old)
        new["init"] = atoms("seen s00" + "".join(f", link s{i:02} s{(i+1)%12:02}" for i in range(12)))
        self.assertEqual(partition(raw(old))[0], partition(raw(new))[0])
        p = GuidedTransferPlanner()
        p.update(m)
        p.plan(old)
        with patch("src.rewrite.planner.search_grounded", return_value=Result("exhausted")):
            obs = p.plan(new)
        self.assertGreater(obs.partial_checks, 0)
        self.assertFalse(obs.cache_hit)
        self.assertEqual(obs.result.status, "false_negative")
        self.assertEqual(p.plan(new).result.status, "verified")

    def test_partial_budget_falls_back(self):
        m, old, new = rings(12, "split", 197)
        p = GuidedTransferPlanner()
        p.update(m)
        p.plan(old)
        with patch("src.rewrite.guided_transfer.MAX_PARTIAL", 2):
            obs = p.plan(new)
        self.assertEqual((obs.partial_checks, obs.match_limit), (2, "partial"))
        self.assertFalse(obs.cache_hit)
        self.assertEqual(obs.proof_status, "certified")

    def test_size_guard_never_skips_evidence(self):
        m, old, new = rings(33, "isolated", 613)
        p = GuidedTransferPlanner()
        p.update(m)
        p.plan(old)
        obs = p.plan(new)
        self.assertEqual(obs.match_limit, "size")
        self.assertFalse(obs.cache_hit)
        self.assertGreater(obs.proof_checks, 0)
