"""Exact projection of BFS states leaves source acceptance and fallback unchanged."""
from unittest import TestCase
from unittest.mock import patch

from src.core import SemanticSignature
from src.experiment.early_cases import LIMITS, workload
from src.experiment.p1 import check
from src.experiment.p1_cases import case
from src.experiment.state_cases import inputs
from src.experiment.transfer_cases import _action, _pred
from src.rewrite.early import CompactSession, EarlySession


class CompactTests(TestCase):
    def test_unused_initial_facts_only(self):
        for background in (False, True):
            for family in ("signal", "packing"):
                model, tasks = inputs(family, 1373, background, 100)
                full, small = EarlySession(model), CompactSession(model)
                for t in tasks:
                    a, b = [s.plan(t, **LIMITS) for s in (full, small)]
                    check(t, b)
                    self.assertEqual((a.result.plan, a.result.expanded, a.result.bindings,
                                      a.build_checks, a.proof_checks),
                                     (b.result.plan, b.result.expanded, b.result.bindings,
                                      b.build_checks, b.proof_checks))
                if background:
                    self.assertGreater(a.search_facts, b.search_facts)

    def test_goal_without_writer_must_be_preserved(self):
        m = SemanticSignature(S_t={"object": None})
        for p in ("required", "other"):
            _pred(m, p, "object")
        s = CompactSession(m)
        for goal, length in (("required a", 0), ("!required a", None)):
            t = case("constant", "", "a:object", "required a, other a", goal, length)
            o = s.plan(t)
            check(t, o)
            self.assertEqual((o.initial_facts, o.search_facts), (2, 1))

    def test_negative_dynamic_condition_and_effect_only_fact(self):
        m = SemanticSignature(S_t={"object": None})
        for p in ("blocked", "written", "done", "unrelated"):
            _pred(m, p, "object")
        _action(m, "start", "x:object", "", "!blocked x")
        _action(m, "finish", "x:object", "", "done x, !written x", "!blocked x")
        t = case("chain", "", "a:object", "blocked a, written a, unrelated a", "done a", 2)
        o = CompactSession(m).plan(t)
        check(t, o)
        self.assertEqual((o.initial_facts, o.search_facts), (3, 2))

    def test_fail_closed_and_restore_full_state(self):
        model, (t,) = workload("signal", 20, 1373, ("fixed_yes",))
        s = CompactSession(model)
        with patch.object(s, "_join", return_value=()):
            o = s.plan(t)
            check(t, o, recovery=True)
            self.assertEqual(o.primary_failure, "false_negative")
            self.assertEqual(o.search_facts, o.initial_facts)
            self.assertEqual(s.plan(t, verification_limit=0).result.status, "verification_limit")
