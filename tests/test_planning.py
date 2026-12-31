from copy import deepcopy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from src.core import Predicate, SemanticSignature
from src.core.pddl_generator import generate_domain, generate_problem
from src.core.planning import plan_checked
from src.core.reference import Reference, ReplayError
from src.core.search import Result, search
from src.core.validation import check_signature, check_task, ModelError
from src.experiment.systems import (
    ExpandOnly, generate_cross_domain_tasks, generate_domain_tasks, load_deltas, load_sigma_0,
)


class Semantics(unittest.TestCase):
    def setUp(self):
        self.sig = ExpandOnly().setup(4, load_sigma_0(), load_deltas())
        self.task = generate_cross_domain_tasks()[0]
        self.ref = Reference.capture(self.sig, self.task)

    def test_malformed_schemas_and_literals(self):
        for mutate in (
            lambda s: s.S_t.update(surface="tray"),
            lambda s: s.S_t.update(tray="missing"),
            lambda s: s.A_t["pick"].effects[1].args.__setitem__(1, "_src"),
            lambda s: s.A_t["pick"].preconditions.append(Predicate("clear", ["x"])),
            lambda s: s.A_t["serve"].parameters[1].__setattr__("type_name", "surface"),
            lambda s: s.C_t["cook_before_serve"].requires.clear(),
            lambda s: s.C_t["safe_pickup"].actions.append("undefined"),
            lambda s: s.A_t["place"].effects.clear(),
            lambda s: s.R_b["on"].param_types.pop(),
            lambda s: s.R_g["hot"].__setattr__("threshold", 2.0),
            lambda s: s.aliases.update(on_tray="in"),
            lambda s: s.aliases.update(on="on_tray"),
        ):
            s = deepcopy(self.sig)
            mutate(s)
            with self.assertRaises(ModelError):
                check_signature(s)
        with self.assertRaises(ValueError):
            SemanticSignature.from_dict({"C_t": {"x": {"condition": [], "consequence": []}}})

    def test_invalid_task_fails_before_search(self):
        for p in (
            Predicate("clear", ["salad_1"]), Predicate("on", ["salad_1"]),
            Predicate("holding", ["robot", "salad_1"]), Predicate("on_tray", ["salad_1", "counter_1"]),
            Predicate("on_tray", ["salad_1", "tray_1"]), Predicate("cooked", ["salad_1"], True),
            Predicate("unknown", []), Predicate("graspable", ["not_present"]),
            Predicate("hand_free", ["robot"], True),
        ):
            t = deepcopy(self.task)
            t["init"].append(p)
            with self.assertRaises(ModelError):
                Reference.capture(self.sig, t)
        t = generate_domain_tasks("domestic")[1]
        t["init"].append(Predicate("hand_free", ["robot"]))
        with self.assertRaises(ModelError):
            check_task(self.sig, t)

    def test_complements_and_negative_goal(self):
        t = generate_domain_tasks("domestic")[2]
        t["goal"] = [Predicate("closed", ["fridge_1"], True)]
        self.assertEqual(plan_checked(Reference.capture(self.sig, t), self.sig).plan,
                         ("open(fridge_1, robot)",))
        t["goal"] = [Predicate("open", ["fridge_1"], True)]
        r = plan_checked(Reference.capture(self.sig, t), self.sig)
        self.assertEqual((r.status, r.plan), ("verified", ()))

    def test_pickup_variants_all_consume_source_and_free_hand(self):
        for name in ("pick", "grasp", "lift", "lift_heavy"):
            step = f"{name}(salad_1, counter_1, robot)"
            r = self.ref.interpreter()
            state = r.replay([step], require_goal=False)
            self.assertIn(("holding", ("robot", "salad_1")), state)
            self.assertNotIn(("on", ("salad_1", "counter_1")), state)
            self.assertNotIn(("hand_free", ("robot",)), state)
            with self.assertRaises(ReplayError):
                r.replay([step, step], require_goal=False)
            with self.assertRaises(ReplayError):
                r.replay([step.replace("counter_1", "tray_1")], require_goal=False)

    def test_handover_keeps_exclusive_location(self):
        t = generate_domain_tasks("domestic")[1]
        t["objects"]["other"] = "agent"
        t["goal"] = [Predicate("holding", ["other", "bowl_1"])]
        ref = Reference.capture(self.sig, t)
        r = plan_checked(ref, self.sig)
        self.assertEqual(r.status, "verified")
        final = ref.interpreter().replay(r.plan)
        self.assertIn(("reachable", ("other", "bowl_1")), final)
        self.assertIn(("hand_free", ("robot",)), final)
        self.assertNotIn(("holding", ("robot", "bowl_1")), final)

    def test_effect_invariant_is_checked_even_if_goal_is_met(self):
        # Corrupt the source itself so a buggy pickup would grant possession twice.
        for name in ("pick", "grasp", "lift", "lift_heavy"):
            self.sig.A_t[name].effects.pop(1)
        ref = Reference.capture(self.sig, self.task)
        with self.assertRaisesRegex(ReplayError, "conflicting direct locations"):
            ref.interpreter().replay(["pick(salad_1, counter_1, robot)"], require_goal=False)

    def test_pickup_and_serving_guards(self):
        for attr in ("hot", "blocked", "fragile", "heavy"):
            t = deepcopy(self.task)
            t["init"].append(Predicate(attr, ["salad_1"]))
            ref = Reference.capture(self.sig, t)
            self.assertEqual(plan_checked(ref, self.sig).status, "unsolvable")
            for name in ("pick", "grasp", "lift", "lift_heavy"):
                with self.assertRaises(ReplayError):
                    ref.interpreter().replay([f"{name}(salad_1, counter_1, robot)"], False)
        t = generate_domain_tasks("restaurant")[2]
        t["init"].pop()
        ref = Reference.capture(self.sig, t)
        self.assertEqual(plan_checked(ref, self.sig).status, "unsolvable")
        del self.sig.C_t["cook_before_serve"]
        self.assertEqual(plan_checked(ref, self.sig).status, "rejected")

    def test_scan_and_file_guards_are_not_bypassed_by_insert(self):
        t = generate_domain_tasks("retail")[1]
        t["init"].pop()
        t["goal"] = [Predicate("in", ["fruit_1", "bag_1"])]
        self.assertEqual(plan_checked(Reference.capture(self.sig, t), self.sig).status, "unsolvable")
        t = dict(name="file_doc", objects={"r": "agent", "d": "document", "b": "felt_bag"},
                 init=[Predicate("holding", ["r", "d"])], goal=[Predicate("in", ["d", "b"])])
        for attr, status in ((None, "unsolvable"), ("stamped", "verified"),
                             ("confidential", "unsolvable")):
            if attr:
                t["init"].append(Predicate(attr, ["d"]))
            self.assertEqual(plan_checked(Reference.capture(self.sig, t), self.sig).status, status)

    def test_frozen_source_and_original_goal(self):
        self.task["goal"].clear()
        self.sig.A_t["serve"].preconditions.clear()
        self.assertEqual(len(self.ref.task()["goal"]), 1)
        self.assertEqual(plan_checked(self.ref, self.sig).status, "rejected")
        for plan in ((), ("serve(salad_1, counter_1, robot)",), ("serve(salad_1, tray_1, robot)",),
                     ("missing()",), ("serve(salad_1)",)):
            with patch("src.core.planning.search", return_value=Result("solved", plan)):
                self.assertEqual(plan_checked(self.ref, self.sig).status, "rejected")

    def test_false_negative_and_budget_are_not_unsolvable(self):
        with patch("src.core.planning.search", return_value=Result("exhausted")):
            self.assertEqual(plan_checked(self.ref, self.sig).status, "false_negative")
            self.assertEqual(plan_checked(self.ref, self.sig, verification_limit=0).status,
                             "verification_limit")
        for key, status in (("max_depth", "depth_limit"), ("nodes_limit", "binding_limit"),
                            ("timeout_ms", "timeout")):
            result = plan_checked(self.ref, self.sig, **{key: 0})
            self.assertEqual(result.status, status)
            self.assertEqual(result.bindings, 0)
        self.assertEqual(plan_checked(self.ref, self.sig, nodes_limit=1).bindings, 1)
        self.assertEqual(plan_checked(self.ref, self.sig, max_depth=2).status, "depth_limit")
        self.assertEqual(plan_checked(self.ref, self.sig, max_depth=3).status, "verified")

    def test_pddl_refuses_ill_typed_external_input(self):
        t = self.task
        domain = generate_domain(self.sig)
        problem = generate_problem(self.sig, t["name"], "lcos-r", t["objects"], t["init"], t["goal"])
        for d, p in ((domain, problem.replace("salad_1 - salad", "salad_1 - tray")),
                     (domain.replace("?dst - tray", "?dst - object"), problem),
                     (domain.replace("(holding ?a ?x)", "(holding ?a ?unbound)"), problem),
                     (domain, problem + ")"), (domain, problem.replace("lcos-r", "other"))):
            self.assertEqual(search(d, p).status, "invalid")

    def test_historical_direct_serves_are_all_rejected(self):
        path = Path(__file__).resolve().parents[1] / "results/phase2/full_results.json"
        history = json.loads(path.read_text(encoding="utf-8"))
        old = next(row for row in history if row["stage"] == 4
                   and row["system"] == "Expand+Rewrite" and row["bfs_config"] == "relaxed")
        fixtures = {t["name"]: t for t in generate_cross_domain_tasks()}
        direct = [r for r in old["task_results"] if r["plan"][0].startswith("serve(")]
        self.assertEqual(len(direct), 13)
        for r in direct:
            t = fixtures[r["task"]]
            # Apply the renamed desk object so rejection cannot rely on an obsolete ID.
            plan = [step.replace("whiteboard_1", "desk_1") for step in r["plan"]]
            with self.assertRaisesRegex(ReplayError, "must have type tray"):
                Reference.capture(self.sig, t).interpreter().replay(plan)

    def test_shelf_load_and_pour_transitions(self):
        t = generate_domain_tasks("retail")[2]
        t["init"].append(Predicate("shelf_load", ["shelf_1"]))
        self.assertEqual(plan_checked(Reference.capture(self.sig, t), self.sig).status, "unsolvable")
        t = dict(name="pour_drink", objects={"r": "agent", "x": "bottle", "y": "cup"},
                 init=[Predicate("holding", ["r", "x"]), Predicate("empty", ["y"])],
                 goal=[Predicate("empty", ["x"]), Predicate("full", ["y"])])
        ref = Reference.capture(self.sig, t)
        state = ref.interpreter().replay(plan_checked(ref, self.sig).plan)
        self.assertNotIn(("empty", ("y",)), state)
        t["init"].append(Predicate("full", ["x"]))
        self.assertEqual(plan_checked(Reference.capture(self.sig, t), self.sig).status, "unsolvable")
