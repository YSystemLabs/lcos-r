"""An independent specification for a tiny, finite pick/place/serve world."""
from itertools import product
import unittest

from src.core import Predicate
from src.core.planning import plan_checked
from src.core.reference import Reference, ReplayError
from src.experiment.systems import ExpandOnly, load_deltas, load_sigma_0
from src.rewrite.engine import compile_verified


def small_model():
    m = ExpandOnly().setup(3, load_sigma_0(), load_deltas())
    m.A_t = {n: m.A_t[n] for n in ("pick", "place", "serve")}
    m.C_t = {n: m.C_t[n] for n in ("safe_pickup", "cook_before_serve")}
    m.C_t["safe_pickup"].actions = ["pick"]
    return m


def worlds():
    for tray, cooked in product((False, True), repeat=2):
        for pos in (["table", "hand", "tray"] if tray else ["table", "hand"]):
            objects = dict(f="food", table="counter", r="agent")
            if tray:
                objects["tray"] = "tray"
            init = [Predicate("reachable", ["r", "f"]), Predicate("graspable", ["f"])]
            if cooked:
                init.append(Predicate("cooked", ["f"]))
            if pos == "hand":
                init.append(Predicate("holding", ["r", "f"]))
            else:
                init.append(Predicate("on", ["f", pos]))
            length = {"tray": 1, "hand": 2, "table": 3}[pos] if cooked and tray else None
            task = dict(name=f"serve_{int(tray)}_{int(cooked)}_{pos}", objects=objects,
                        init=init, goal=[Predicate("served", ["f"])],
                        expected_status="verified" if length else "unsolvable")
            if length:
                task["expected_length"] = length
            yield task, pos, cooked, tray, length


def expected_step(pos, cooked, tray, action, dst):
    """Handwritten truth table, independent of predicates and planner action schemas."""
    if dst == "tray" and not tray:
        return None
    if action == "pick" and pos == dst:
        return "hand", False
    if action == "place" and pos == "hand":
        return dst, False
    if action == "serve" and cooked and pos == dst == "tray":
        return "tray", True
    return None


def projection(state):
    positions = [args[1] for n, args in state if n == "on" and args[0] == "f"]
    if ("holding", ("r", "f")) in state:
        positions.append("hand")
    (pos,) = positions
    return pos, ("served", ("f",)) in state


class FiniteWorld(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = small_model()
        cls.worlds = list(worlds())
        cls.artifact = compile_verified(cls.source, [t[0] for t in cls.worlds], "world-1")
        cls.compiled = cls.artifact.compiled()

    def test_permissions_and_successors(self):
        actions = list(product(("pick", "place", "serve"), ("table", "tray")))
        for t, pos, cooked, tray, _ in self.worlds:
            for model in (self.source, self.compiled):
                interpreter = Reference.capture(model, t).interpreter()
                for action, dst in actions:
                    text = f"{action}(f, {dst}, r)"
                    with self.subTest(world=t["name"], action=text, compiled=model is self.compiled):
                        expected = expected_step(pos, cooked, tray, action, dst)
                        if expected is None:
                            with self.assertRaises(ReplayError):
                                interpreter.replay([text], require_goal=False)
                        else:
                            state = interpreter.replay([text], require_goal=False)
                            self.assertEqual(projection(state), expected)
                            self.assertEqual(("hand_free", ("r",)) in state, expected[0] != "hand")

    def test_reachability_and_shortest_length(self):
        self.assertEqual(len(self.worlds), 10)
        self.assertTrue(all(r["verified"] for r in self.artifact.log()[:2]))
        for t, pos, cooked, tray, length in self.worlds:
            ref = Reference.capture(self.source, t)
            for model in (self.source, self.compiled):
                with self.subTest(world=t["name"], compiled=model is self.compiled):
                    result = plan_checked(ref, model)
                    self.assertEqual(result.status, t["expected_status"])
                    if length:
                        self.assertEqual(len(result.plan), length)
                        self.assertEqual(projection(ref.interpreter().replay(result.plan)), ("tray", True))
                    else:
                        self.assertEqual(result.plan, ())
                        self.assertEqual(ref.interpreter().reachability(), "unreachable")
