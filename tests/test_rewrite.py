from copy import deepcopy
from dataclasses import asdict
import json
import unittest
from unittest.mock import patch

from scripts.build_signatures import build_domain_delta, guard, query
from src.core import BoolPredicate, Predicate
from src.core.pddl_generator import generate_domain, generate_problem
from src.core.planning import plan_checked
from src.core.reference import Reference
from src.core.rules import evaluate_rule, expand_rules
from src.core.test_suite import run_q_t
from src.core.validation import check_signature, check_task, ModelError
from src.experiment.regression import stage_tasks
from src.experiment.systems import (
    DOMAINS, ExpandOnly, generate_cross_domain_tasks, generate_domain_tasks, load_deltas, load_sigma_0,
)
from src.rewrite import pass1_predicate_elimination as lower
from src.rewrite import pass2_rule_folding as fold
from src.rewrite.engine import compile_verified, contract, RewriteArtifact, run_full_rewrite


class Rewrites(unittest.TestCase):
    def setUp(self):
        self.source = ExpandOnly().setup(4, load_sigma_0(), load_deltas())
        self.tasks = generate_cross_domain_tasks()

    def test_all_stages_and_reproducible_build(self):
        base, deltas = load_sigma_0(), load_deltas()
        for i, d in enumerate(DOMAINS):
            rebuilt = build_domain_delta(d)
            self.assertEqual(rebuilt.to_json(), ([base] + deltas)[i].to_json())
            s = ExpandOnly().setup(i, base, deltas)
            check_signature(s)
            tasks = stage_tasks("single", i) + stage_tasks("cross", i)
            art = compile_verified(s, tasks, f"stage-{i}")
            self.assertTrue(all(r["verified"] for r in art.log()[:2]))
            self.assertEqual(art.restore().to_dict(), s.to_dict())
            self.assertEqual(generate_domain(s), generate_domain(art.compiled()))
            suite = run_q_t(art.compiled(), tasks, source=s)
            self.assertEqual(suite.failed, 0, suite.to_dict())

    def test_s4_outcomes_and_corpus_size(self):
        tasks = stage_tasks("single", 4) + self.tasks
        self.assertEqual(len(tasks), 51)
        self.assertEqual(len(generate_cross_domain_tasks(60)), 30)
        self.assertEqual(len(generate_domain_tasks("domestic", 30)), 10)
        self.assertEqual(len({t["name"] for t in tasks}), 51)
        self.assertEqual(sum(t.get("expected_status") == "unsolvable" for t in tasks), 7)
        out = compile_verified(self.source).compiled()
        for t in tasks:
            ref = Reference.capture(self.source, t)
            def problem(sig):
                return generate_problem(sig, t["name"], "lcos-r", t["objects"], t["init"], t["goal"])
            self.assertEqual(problem(self.source), problem(out))
            before, after = (plan_checked(ref, s) for s in (self.source, out))
            self.assertEqual(before.status, t.get("expected_status", "verified"))
            self.assertEqual((before.status, before.plan, before.bindings, before.expanded),
                             (after.status, after.plan, after.bindings, after.expanded))

    def test_views_preserve_the_narrow_public_types_in_all_contexts(self):
        t = self.tasks[0]
        self.source.C_t["on_tray_guard"] = guard("on_tray_guard", "serve", "on_tray x dst")
        out, info = lower.apply(self.source)
        self.assertEqual(len(info["lowered"]), 6)
        self.assertNotIn("on_tray", out.R_b)
        self.assertIn("on_tray", self.source.R_b)
        self.assertEqual(out.A_t["serve"].preconditions[0].name, "on")
        self.assertEqual(out.A_t["restock"].effects[0].name, "on")
        self.assertEqual(out.C_t["on_tray_guard"].requires[0].name, "on")
        rule = next(r for r in out.rules if r["name"] == "logistics_complete")
        self.assertEqual(rule["body"][-1]["name"], "on")
        for field in ("init", "goal"):
            bad = deepcopy(t)
            bad[field].append(Predicate("on_tray", ["salad_1", "counter_1"]))
            for s in (self.source, out):
                with self.assertRaises(ModelError):
                    check_task(s, bad)
        self.assertEqual(contract(out), contract(self.source))

    def test_no_implicit_synonyms(self):
        del self.source.aliases["on_tray"]
        # A partly independent predicate cannot be supplied by a generic placement.
        out = compile_verified(self.source).compiled()
        self.assertIn("on_tray", out.R_b)
        ref = Reference.capture(self.source, self.tasks[0])
        self.assertEqual(plan_checked(ref, out).status, "unsolvable")
        self.source.R_b["same_shape"] = BoolPredicate("same_shape", 2, ["item", "tray"])
        self.assertIn("same_shape", lower.apply(self.source)[0].R_b)

    def test_queries_survive_body_sharing(self):
        s = self.source
        s.rules.extend([
            query("fresh", "v:food", "cooked v, portioned v"),
            query("neg", "v:food", "!cooked v, portioned v"),
            query("choice", "v:food", "cooked v, portioned v", op="any"),
            query("narrow", "v:salad", "cooked v, portioned v"),
            query("same_var", "x:item y:item", "calibrated x, !assembled x x"),
            query("with_neg", "u:item v:item", "calibrated u, !assembled u v"),
        ])
        out, info = fold.apply(s)
        self.assertEqual(info["shared"], {"fresh": "dish_ready", "with_neg": "assembly_ready"})
        self.assertEqual(expand_rules(out.rules), s.rules)
        self.assertEqual(fold.apply(out)[0].to_dict(), out.to_dict())
        self.assertEqual({r["name"] for r in s.rules}, {r["name"] for r in out.rules})
        for facts in ([], [Predicate("cooked", ["f"])],
                      [Predicate("cooked", ["f"]), Predicate("portioned", ["f"])]):
            for name in ("fresh", "neg", "choice", "dish_ready", "narrow"):
                def observe(sig):
                    return evaluate_rule(sig, name, ["f"], {"f": "salad"}, facts)
                self.assertEqual(observe(s), observe(out))
                if name in ("fresh", "dish_ready"):
                    self.assertEqual(observe(out), len(facts) == 2)
        out.rules[-1]["ref"] = "with_neg"
        with self.assertRaises(ValueError):
            check_signature(out)

    def test_unrelated_heads_never_vanish(self):
        out, info = fold.apply(self.source)
        self.assertEqual(info["shared"], {})
        self.assertEqual(len(out.rules), 12)
        for name, typ, facts in (("laundry_ready", "shirt", ["dirty"]),
                                 ("checkout_ready", "fruit", ["scanned", "bagged"]),
                                 ("dish_ready", "food", ["cooked", "portioned"]),
                                 ("doc_processed", "document", ["stamped", "filed"])):
            self.assertFalse(evaluate_rule(out, name, ["x"], {"x": typ}, []))
            self.assertTrue(evaluate_rule(out, name, ["x"], {"x": typ},
                                          [Predicate(f, ["x"]) for f in facts]))

    def test_durable_roundtrip_idempotence_and_q_growth(self):
        before = self.source.to_json()
        a = compile_verified(self.source, self.tasks[:1], "old")
        art = RewriteArtifact(**json.loads(json.dumps(asdict(a))))
        self.source.A_t.clear()
        self.tasks[0]["init"].clear()
        self.assertEqual(art.restore().to_json(), before)
        self.assertEqual(compile_verified(art.compiled()).compiled().to_dict(), art.compiled().to_dict())
        negative = next(t for t in self.tasks if t["expected_status"] == "unsolvable")
        rechecked = art.revalidate([negative], test_version="new")
        self.assertEqual(rechecked.log()[0]["tasks"], 2)
        self.assertEqual(rechecked.log()[1]["test_version"], "new")
        self.assertEqual(rechecked.log()[-1]["source_observations"][negative["name"]][0],
                         "unsolvable")
        self.assertEqual(rechecked.restore().to_json(), before)
        self.assertEqual(rechecked.compiled().to_json(), art.compiled().to_json())

    def test_rollback_mutating_pass_dropping_a_guard(self):
        before = self.source.to_json()
        def corrupt(s):
            del s.C_t["cook_before_serve"]
            return s, {}
        with patch.object(lower, "apply", corrupt):
            a = compile_verified(self.source, self.tasks[:1])
        self.assertTrue(a.log()[0]["rollback"])
        self.assertIn("contract", a.log()[0]["reason"])
        self.assertEqual(a.compiled().to_json(), before)
        self.assertEqual(self.source.to_json(), before)

    def test_rollback_keeps_previous_verified_pass(self):
        def corrupt(s):
            s.rules.pop()
            return s, {}
        with patch.object(fold, "apply", corrupt):
            a = compile_verified(self.source)
        self.assertTrue(a.log()[0]["verified"])
        self.assertTrue(a.log()[1]["rollback"])
        self.assertEqual(a.compiled().to_dict(), lower.apply(self.source)[0].to_dict())

    def test_failed_or_unknown_observation_cannot_certify_a_pass(self):
        from src.core.search import Result
        with patch("src.rewrite.engine.plan_checked", side_effect=[
                Result("verified", ("a",)), Result("timeout"), Result("verified", ("a", "b"))]):
            a = compile_verified(self.source, self.tasks[:1])
        self.assertTrue(all(step.get("rollback") for step in a.log()[:2]))
        t = self.tasks[0]
        t["expected_length"] = 1
        with self.assertRaisesRegex(ModelError, "length"):
            compile_verified(self.source, [t])
        del t["expected_length"]
        t["expected_status"] = "unsolvable"
        with self.assertRaises(ModelError):
            compile_verified(self.source, [t])

    def test_pass_three_is_explicitly_skipped(self):
        out, log = run_full_rewrite(self.source, self.tasks[0])
        self.assertTrue(log[2]["skipped"])
        self.assertFalse(log[2]["verified"])
        self.assertEqual(out.C_t, self.source.C_t)
        self.assertEqual(contract(out), contract(self.source))
