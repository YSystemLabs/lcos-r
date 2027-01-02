"""Regression tests for independent single-successor decisions and interrupted scans."""
from unittest import TestCase

from scripts.audit_reuse import faults
from src.core import SemanticSignature
from src.core.local_proof import Meter, Rule
from src.core.minimum import replay_projected_goal
from src.core.reference import Reference
from src.core.support import Scope
from src.experiment.p1 import check
from src.experiment.p1_cases import atoms, case
from src.experiment.reach_cases import BUDGETS, guarded
from src.experiment.reuse_cases import SEEDS, workload
from src.experiment.transfer_cases import _action, _pred
from src.rewrite.planner import Observation
from src.rewrite.reachability import ReachabilitySession


def wires():
    m = SemanticSignature(S_t={"object": None, "pin": "object"})
    _pred(m, "lit", "pin")
    _pred(m, "out", "pin")
    _pred(m, "wire", "pin pin")
    _pred(m, "cut", "pin pin")
    m.aliases["out"] = "lit"
    _action(m, "send", "u:pin v:pin", "lit u", "lit v", "wire v u, !cut u v")
    task = case("pins", "", "a:pin b:pin c:pin d:pin g:pin",
                "lit a, lit b, wire c a, wire c b", "out g", None)
    s = ReachabilitySession(m, "combined")
    s._engine.probe = s._engine._support.probe = False
    return s, task


class ReuseTests(TestCase):
    def test_shared_destination_has_one_live_decision(self):
        s, task = wires()
        r = s.load(task)
        o = s.plan(r)
        check(task, o)
        self.assertEqual((o.group_checks, o.source_group_checks), (1, 1))
        self.assertEqual((o.terminal_skips, o.source_terminal_skips), (2, 2))
        self.assertEqual((o.group_reads, o.source_group_reads), (2, 2))
        same = s.plan(r)
        self.assertEqual((same.group_reads, same.source_group_reads), (0, 0))
        r = s.apply(r, add=atoms("wire g d"))
        new = s.plan(r)
        check(task, new)
        self.assertEqual((new.group_hits, new.source_group_hits), (1, 1))
        self.assertEqual((new.group_checks, new.source_group_checks), (0, 0))
        r = s.apply(r, add=atoms("wire d c"))
        o = s.plan(r)
        self.assertEqual((o.group_checks, o.source_group_checks), (1, 1))
        self.assertEqual((o.result.status, len(o.result.plan)), ("verified", 3))
        r = s.apply(r, remove=atoms("wire d c"))
        check(task, s.plan(r))

    def test_goal_alias_negative_goal_and_toggling_sign(self):
        s, t = wires()
        r = s.load(t)
        check(t, s.plan(r))
        for target, length in (("!out c, out g", None), ("lit c", 1), ("out g", None)):
            r = s.apply(r, goal=atoms(target))
            o = s.plan(r)
            self.assertFalse(o.primary_failure)
            self.assertEqual(o.result.status, "unsolvable" if length is None else "verified")
            if " c" in target:
                self.assertIn(("lit", ("c",)), s._engine.forward.parents)
                self.assertIn(("lit", ("c",)), s._engine._support.reached)
        # Switching sign alone keeps membership in the union of goal atoms.
        r = s.apply(r, goal=atoms("out c"))
        self.assertEqual(len(s.plan(r).result.plan), 1)

    def test_merge_split_delete_last_seed_and_discard_empty_buckets(self):
        s, t = wires()
        r = s.load(t)
        check(t, s.plan(r))
        for add, remove, length in (
            ("wire g a", "", 1), ("cut a g", "", None), ("", "wire c a", None),
            ("", "cut a g", 1), ("wire g c", "wire g a, lit b", None),
            ("lit b", "", 2), ("", "wire c b", None), ("wire c a", "", 2),
        ):
            r = s.apply(r, add=atoms(add), remove=atoms(remove))
            o = s.plan(r)
            self.assertFalse(o.primary_failure)
            self.assertEqual((o.result.status, len(o.result.plan)),
                             ("unsolvable" if length is None else "verified", length or 0))
            e = s._engine
            a, b = e.planning.leaves, e.reference.world.leaves
            self.assertEqual(dict(a.by_end), dict(b.groups))
            self.assertEqual(a.other, b.ordinary)
            self.assertTrue(all(a.by_end.values()))
            self.assertEqual(set(a.end_of) | a.other, e.planning.starts)
            self.assertEqual(set(b.inputs), e.reference.world.starts)

    def test_gap_and_full_snapshot_never_reuse_previous_decision(self):
        s, t = wires()
        r = s.load(t)
        s.plan(r)
        r = s.apply(r, add=atoms("wire g c"))
        r = s.apply(r, remove=atoms("lit b"))
        o = s.plan(r)
        self.assertEqual((o.route, len(o.result.plan), o.group_hits, o.source_group_hits), ("gap", 2, 0, 0))
        o = s.plan(s.load(t))
        check(t, o)
        self.assertEqual((o.group_hits, o.source_group_hits), (0, 0))

    def test_dense_and_sparse_endpoints_with_real_limits(self):
        for family, stops in (("wider", 0), ("scatter", 1)):
            m, rows = workload(family, 1201, SEEDS[0])
            s = ReachabilitySession(m, "combined")
            for i, frame in enumerate(rows[:3]):
                r = s.apply(r, **frame.update) if i else s.load(frame.task)
                o = s.plan(r, **BUDGETS)
                check(frame.expected(), o)
                self.assertLessEqual(max(o.forward_checks, o.source_forward_checks), 64)
                self.assertEqual((o.forward_mode == "bypass", o.source_forward_mode == "bypass"),
                                 (i < stops, i < stops))
                if i < stops:
                    self.assertIsNone(s._engine.forward.version)
                    self.assertIsNone(s._engine._support.version)
                    self.assertEqual((o.resumed, o.source_resumed, o.kept, o.proof_rules),
                                     (16, 32, 975, 975))
                else:
                    self.assertEqual((o.kept, o.proof_rules), (7 + i % 2,) * 2)

    def test_resume_does_not_reset_the_hard_budget(self):
        m, rows = workload("pins17", 1000, SEEDS[0])
        s = ReachabilitySession(m, "combined", forward_limit=0)
        rev = s.load(rows[0].task)
        limited = s.plan(rev, instance_limit=16)
        self.assertEqual((limited.result.status, limited.generated), ("instance_limit", 16))
        ok = s.plan(rev, instance_limit=17)
        check(rows[0].expected(), ok)
        self.assertEqual((ok.generated, ok.resumed, ok.build_checks, ok.source_resumed), (17, 16, 34, 32))
        for cap in (0, 16, 64, 65, 66, 120):
            o = s.plan(rev, verification_limit=cap)
            self.assertEqual(o.result.status, "verification_limit")
            self.assertLessEqual(o.dfs_checks + o.build_checks + o.proof_checks, cap)

    def test_multiple_actions_disable_leaf_filter(self):
        m, rows = guarded()
        session = ReachabilitySession(m, "combined")
        for f in rows:
            o = session.plan(session.load(f.task), **BUDGETS)
            check(f.expected(), o)
            self.assertEqual((o.group_reads, o.source_group_reads, o.group_checks, o.source_group_checks),
                             (0, 0, 0, 0))

    def test_stale_planner_decision_cannot_certify_wrong_answer(self):
        results = list(faults())
        self.assertEqual([r["veto"] for r in results], ["verification_limit", "false_negative", "nonminimal"])
        self.assertEqual([r["corrected"] for r in results], [0, 2, 2])

    def test_repaired_path_must_survive_full_replay_and_budget(self):
        s, t = wires()
        t["goal"] = atoms("out c")
        sig = s._engine._source
        world = Reference.capture(sig, t)
        yes = frozenset({("lit", ("a",))})
        end = frozenset({("lit", ("c",))})
        rule = Rule("send", ("a", "c"), yes, frozenset(), end, frozenset())
        scope = Scope(frozenset(), yes, end, frozenset(), yes | end, frozenset({rule}))
        self.assertIsNone(replay_projected_goal(world, scope, 0, Meter(20), Observation()))
        self.assertIsNone(replay_projected_goal(world, scope, 1, Meter(0), Observation()))
        self.assertEqual(replay_projected_goal(world, scope, 1, Meter(1), Observation()), ("send(a, c)",))
        # A damaged projected rule claims the same effect from a nonexistent wire.
        bad = rule._replace(args=("d", "c"))
        forged = Scope(frozenset(), yes, end, frozenset(), yes | end, frozenset({bad}))
        self.assertIsNone(replay_projected_goal(world, forged, 1, Meter(1), Observation()))
