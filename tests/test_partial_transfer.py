"""Object-domain changes must be checked before transferring proof states."""
from copy import deepcopy
from dataclasses import replace
from unittest import TestCase
from unittest.mock import patch

from src.core import SemanticSignature
from src.core.local_proof import Meter
from src.core.reference import Reference
from src.core.support import SourceSupport, corresponding
from src.experiment.p1_cases import atoms, case
from src.experiment.partial_audit import audit_certificate, force_exhaustion, shadow
from src.experiment.partial_cases import FAMILIES, JOBS, attachments, workload
from src.experiment.transfer_cases import _action, _pred
from src.rewrite.partial_transfer import PartialTransferPlanner


class SupportTests(TestCase):
    def test_grow_block_live_shrink(self):
        for family in FAMILIES:
            m, tasks = workload(family, 32, 311, JOBS + ("near", "shrink"))
            p = PartialTransferPlanner()
            p.update(m)
            results = [p.plan(t, max_depth=14) for t in tasks]
            self.assertEqual([bool(o.cache_hit) for o in results],
                             [False, True, True, False, False, True])
            for t, obs in zip(tasks, results):
                self.assertEqual(t["expected_status"], obs.result.status)
                if obs.cache_hit:
                    self.assertEqual(len(obs.transfer_map), obs.scope_objects)
                    self.assertGreater(shadow(p, m, t, obs), 0)
                    self.assertEqual(obs.proof_checks, 0)
            self.assertEqual(force_exhaustion(p, tasks[3]), "false_negative")

    def test_blocked_writer_becomes_active(self):
        m, (seed, blocked) = workload("locks", 32, 499, ("seed", "blocked"))
        p = PartialTransferPlanner()
        p.update(m)
        p.plan(seed)
        obs = p.plan(blocked)
        self.assertTrue(obs.cache_hit)
        cert = p._current._evidence[obs.evidence_slot]
        changed = dict(blocked, init=[x for x in blocked["init"] if x.name != "jam"])
        with self.assertRaises(ValueError):
            audit_certificate(Reference.capture(m, changed).interpreter(), cert, dict(obs.transfer_map))
        force_exhaustion(p, changed)
        self.assertEqual(len(p.plan(changed).result.plan), 2)

    def test_positive_and_negative_blockers_with_writers_are_dynamic(self):
        for family, action, params, effect in (
                ("locks", "repair", "k:key", "!jam k"),
                ("packing", "repair", "k:key", "!fault k"),
                ("signal", "open_link", "a:site b:site", "!cut a b")):
            m, (seed, blocked) = workload(family, 10, 311, ("seed", "blocked"))
            p = PartialTransferPlanner()
            p.update(m)
            p.plan(seed)
            self.assertTrue(p.plan(blocked, max_depth=14).cache_hit)
            _action(m, action, params, "", effect)
            self.assertEqual(p.update(m), 0)
            self.assertEqual(p.plan(blocked, max_depth=14).result.status, "verified")
        m, (seed, enlarged) = workload("locks", 10, 311, ("seed", "grow"))
        p.update(m)
        p.plan(seed)
        _action(m, "supply", "k:spare d:door s:slot", "", "fits k d s")
        self.assertEqual(p.update(m), 0)
        self.assertEqual(p.plan(enlarged).result.status, "verified")

    def test_new_object_in_previously_empty_type(self):
        m = SemanticSignature(S_t={"object": None, "panel": "object", "tool": "object"})
        _pred(m, "onboard", "panel")
        _action(m, "connect", "x:panel t:tool", "", "onboard x")
        small = case("q", "", "x:panel", "", "onboard x", None)
        expanded = case("q", "", "y:panel t:tool", "", "onboard y", 1)
        p = PartialTransferPlanner()
        p.update(m)
        self.assertEqual(p.plan(small).result.status, "unsolvable")
        force_exhaustion(p, expanded)
        self.assertEqual(p.plan(expanded).result.status, "verified")

    def test_effect_unification_and_repeated_parameter(self):
        m = SemanticSignature(S_t={"object": None, "station": "object", "special": "station"})
        _pred(m, "pair", "station station")
        _action(m, "diagonal", "v:special", "", "pair v v")
        p = PartialTransferPlanner()
        p.update(m)
        for d, expected in (("a b", "unsolvable"), ("a a", "unsolvable"), ("b b", "verified")):
            t = case("query", "", "a:station b:special", "", "pair " + d, None)
            self.assertEqual(p.plan(t).result.status, expected)

    def test_full_audit_rejects_broken_projection_and_guard(self):
        m, (t,) = workload("packing", 10, 311, ("seed",))
        p = PartialTransferPlanner()
        p.update(m)
        p.plan(t)
        cert = p._current._evidence[0]
        scope = cert.scope
        ident = {x: x for x, _ in scope.objects}
        r = next(r for r in scope.rules if r.name == "mark_approved")
        corrupted = replace(scope, rules=(scope.rules - {r}) | {r._replace(no=frozenset())})
        self.assertEqual(scope.key(), corrupted.key())
        self.assertFalse(corresponding(scope, corrupted, ident, {}))
        world = Reference.capture(m, t).interpreter()
        for bad in (replace(cert, scope=corrupted), replace(cert, states=frozenset([scope.initial]))):
            with self.assertRaises(ValueError):
                audit_certificate(world, bad, ident)

    def test_wrong_witness_and_caps_return_to_proving(self):
        m, ts = workload("signal", 10, 311)
        p = PartialTransferPlanner()
        p.update(m)
        p.plan(ts[0])
        with patch("src.rewrite.partial_transfer.extend", return_value=iter([{}])):
            obs = p.plan(ts[1])
            self.assertFalse(obs.cache_hit)
            self.assertGreater(obs.proof_checks, 0)
        with patch("src.rewrite.partial_transfer.MAX_CANDIDATES", 0):
            obs = p.plan(ts[2], max_depth=14)
            self.assertEqual(obs.match_limit, "candidates")
            self.assertEqual(obs.proof_status, "support_proved")
        for limit in (0, 1, 5):
            obs = p.plan(ts[1], verification_limit=limit)
            self.assertFalse(obs.cache_hit)
            self.assertEqual(obs.result.status, "verification_limit")
            self.assertLessEqual(obs.build_checks + obs.proof_checks + obs.dfs_checks, limit)
        self.assertEqual(p.plan(ts[1], instance_limit=0).result.status, "instance_limit")

    def test_unrelated_version_then_failed_update(self):
        m, tasks = workload("signal", 10, 499)
        p = PartialTransferPlanner()
        _pred(m, "other", "site")
        p.update(m)
        p.plan(tasks[0])
        _action(m, "log", "x:site", "", "other x")
        self.assertEqual(p.update(m), 1)
        invalid = deepcopy(m)
        invalid.A_t["log"].effects = atoms("missing x")
        with self.assertRaises(ValueError):
            p.update(invalid)
        self.assertEqual(p.plan(tasks[1]).cache_hit, "cross")
        m.aliases.clear()
        self.assertEqual(p.update(m), 0)
        self.assertEqual(p.plan(tasks[1]).proof_status, "support_proved")

    def test_repeated_use_cannot_skip_source_coverage(self):
        m, seed, extra = next(attachments())
        p = PartialTransferPlanner()
        p.update(m)
        p.plan(seed)
        obs = p.plan(extra)
        self.assertTrue(obs.cache_hit)
        self.assertGreater(obs.build_checks, 0)
        world = Reference.capture(m, extra).interpreter()
        self.assertEqual(len(SourceSupport(world.sig).extract(world, Meter(200)).objects), 4)
