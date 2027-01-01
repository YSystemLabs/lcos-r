"""P1.5 invariants, including negative goals, cache invalidation and rejection."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from src.core import Predicate
from src.core.reference import Interpreter, Reference
from src.core.search import Result
from src.core.validation import ModelError
from src.experiment.p1 import check
from src.experiment.p15 import source_model
from src.experiment.p15_cases import fixed, grow, heldout
from src.experiment.systems import generate_domain_tasks
from src.rewrite.locality import LocalSession, STRATEGIES, choose_slice


class DecisionRule(unittest.TestCase):
    def test_fixed_thresholds_and_one_step_exception(self):
        empty = frozenset()
        x, y = ("p", ("x",)), ("p", ("y",))
        no_effect = ("nothing", (), empty, empty, empty, empty)
        done = ("both", (), empty, empty, frozenset({x}), frozenset({y}))
        def decide(n, single=False, direct=False):
            moves = (no_effect,) * (n - 1) + ((done if direct else no_effect),)
            return choose_slice(moves, frozenset({y}), frozenset({x}),
                                empty if single else frozenset({y}))
        self.assertFalse(decide(11))
        self.assertTrue(decide(12))
        self.assertFalse(decide(47, single=True))
        self.assertTrue(decide(48, single=True))
        self.assertFalse(decide(48, direct=True))
        self.assertFalse(choose_slice((no_effect,) * 48, empty, empty, empty))


class VersionedPlanning(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source, cls.old = source_model()
        cls.serve = generate_domain_tasks("restaurant")[2]

    def test_same_identifier_changes_never_reuse_plan_or_proof(self):
        for arm in STRATEGIES:
            session = LocalSession(self.source, arm)
            t = deepcopy(self.serve)
            self.assertEqual(session.plan(t).result.status, "verified")
            t["init"].pop()
            self.assertEqual(session.plan(t).result.status, "unsolvable")
            t["goal"] = [Predicate("served", ["noodle_1"], True)]
            self.assertEqual(session.plan(t).result.plan, ())
            self.assertEqual(session.plan(t).result.status, "verified")
            t["objects"]["tray_1"] = "shelf"
            self.assertEqual(session.plan(t).result.status, "invalid")
            self.assertEqual(session.plan(self.serve).result.status, "verified")

    def test_revisions_and_guard_changes(self):
        source = deepcopy(self.source)
        old = LocalSession(source, "auto")
        source.C_t["cook_before_serve"].requires = [Predicate("portioned", ["x"])]
        changed = LocalSession(source, "auto")
        source.C_t["cook_before_serve"].requires.clear()
        with self.assertRaises(ModelError):
            LocalSession(source, "auto")
        self.assertEqual(old.plan(self.serve).result.status, "verified")
        self.assertEqual(changed.plan(self.serve).result.status, "unsolvable")
        source = deepcopy(self.source)
        source.A_t["serve"].effects = [Predicate("portioned", ["x"])]
        self.assertEqual(LocalSession(source, "auto").plan(self.serve).result.status, "unsolvable")
        self.assertEqual(old.plan(self.serve).result.status, "verified")

    def test_independent_replay_and_negative_dfs_still_run_per_request(self):
        session = LocalSession(self.source, "indexed")
        with patch.object(Interpreter, "replay", autospec=True, side_effect=Interpreter.replay) as replay:
            for _ in range(2):
                self.assertEqual(session.plan(self.serve).result.status, "verified")
            self.assertEqual(replay.call_count, 2)
        t = fixed()[-1]
        with patch.object(Interpreter, "reachability", autospec=True,
                          side_effect=Interpreter.reachability) as dfs:
            self.assertEqual(session.plan(t).result.status, "unsolvable")
            self.assertEqual(session.plan(t, verification_limit=0).result.status, "verification_limit")
            self.assertEqual(dfs.call_count, 2)

    def test_fabricated_plan_and_false_exhaustion_do_not_pass(self):
        t = deepcopy(self.serve)
        t["init"].pop()
        for arm in ("snapshot", "indexed", "auto"):
            s = LocalSession(self.source, arm)
            with patch("src.rewrite.planner.search_grounded",
                       return_value=Result("solved", ("serve(noodle_1, tray_1, robot)",))):
                self.assertEqual(s.plan(t).result.status, "rejected")
            with patch("src.rewrite.planner.search_grounded", return_value=Result("exhausted")):
                self.assertEqual(s.plan(self.serve).result.status, "false_negative")

    def test_signed_writer_coverage_and_order(self):
        model = grow(self.source, 12, False)
        baselines = [LocalSession(model, name) for name in ("p1", "snapshot", "indexed")]
        for t in self.old + list(heldout()):
            obs = [s.plan(t) for s in baselines]
            for o in obs:
                check(t, o)
            self.assertEqual(len({(o.result.status, o.result.plan, o.result.bindings,
                                   o.generated, o.kept) for o in obs}), 1, t["name"])

    def test_growth_separates_related_and_unrelated_actions(self):
        sessions = [LocalSession(s, "auto") for s in
                    (self.source, grow(self.source, 12, False), grow(self.source, 12, True))]
        t = fixed()[1]
        base, unrelated, linked = [s.plan(t) for s in sessions]
        for o in (base, unrelated, linked):
            check(t, o)
        self.assertEqual(base.schemas_visited, unrelated.schemas_visited)
        self.assertEqual(base.generated, unrelated.generated)
        self.assertEqual(linked.generated, base.generated + 24)
        t["goal"] = [Predicate("logged_11", ["b"])]
        self.assertEqual(sessions[0].plan(t).result.status, "invalid")
        self.assertEqual(sessions[1].plan(t).result.plan, ("inspect_11(b, r)",))

    def test_templates_and_inputs_are_not_mutated(self):
        before = self.source.to_json()
        cases = list(heldout())
        self.assertEqual(len({t["name"] for t in cases}), 32)
        self.assertFalse({t["name"] for t in cases} & {t["name"] for t in self.old})
        session = LocalSession(self.source, "auto")
        snapshot = deepcopy(cases)
        for task in cases:
            obs = session.plan(task)
            check(task, obs)
            if obs.result.status == "verified":
                Reference.capture(self.source, task).interpreter().replay(obs.result.plan)
            renamed = dict(task, name="other", expected_status="invalid", expected_length=123)
            again = session.plan(renamed)
            self.assertEqual((obs.sliced, obs.result.plan, obs.result.status),
                             (again.sliced, again.result.plan, again.result.status))
        self.assertEqual(before, self.source.to_json())
        self.assertEqual(snapshot, cases)
