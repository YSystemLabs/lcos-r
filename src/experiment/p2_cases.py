"""P2 fixed inputs. No dependency on either solver or proof implementation."""
from collections import deque
from itertools import product

from src.core import ActionTemplate, BoolPredicate, Constraint, Predicate, SemanticSignature, TypedParam
from src.experiment.p1_cases import case

FAMILIES = ("permit", "seal", "exclusive", "chain")
SIZES = (0, 4, 8)
BLOCKS = 6
ARMS = ("full", "local", "damaged")


def _model():
    return SemanticSignature(S_t={"object": None, "panel": "object", "terminal": "panel"})


def _literals(model, words):
    out = []
    for w in words.split():
        name = w.lstrip("!")
        model.R_b.setdefault(name, BoolPredicate(name, 1, ["panel"]))
        out.append(Predicate(name, ["x"], w.startswith("!")))
    return out


def _act(m, name, pre, effects, guard=""):
    m.A_t[name] = ActionTemplate(name, [TypedParam("x", "panel")],
                                _literals(m, pre), _literals(m, effects))
    if guard:
        m.C_t[name + "_guard"] = Constraint(name + "_guard", [name], _literals(m, guard))


def _task(name, start, goal, length):
    def atoms(words):
        return ", ".join(w + " obj" for w in words.split())
    return case(name, "", "obj:terminal", atoms(start), atoms(goal), length)


def switches():
    m = _model()
    for side, other in (("red", "blue"), ("blue", "red")):
        _act(m, "select_" + side, "!" + other, side, "!jam")
        _act(m, "reset_" + side, side, "!" + side)
    _act(m, "repair", "jam", "!jam", "key")
    m.R_b["lit"] = BoolPredicate("lit", 1, ["terminal"])
    m.aliases["lit"] = "red"
    return m


def worlds():
    """Handwritten graph of a three-position switch, lock and static key."""
    for start, jam, key in product(range(3), (0, 1), (0, 1)):
        distances = {(start, jam): 0}
        q = deque(distances)
        while q:
            pos, stuck = here = q.popleft()
            children = []
            if pos:
                children.append((0, stuck))
            elif not stuck:
                children.extend([(1, 0), (2, 0)])
            if stuck and key:
                children.append((pos, 0))
            for child in children:
                if child not in distances:
                    distances[child] = distances[here] + 1
                    q.append(child)

        initial = " ".join(n for n, on in zip(("red", "blue", "jam", "key"),
                                                (start == 1, start == 2, jam, key)) if on)
        for i, signs in enumerate(product((-1, 0, 1), repeat=3)):
            if not any(signs):
                continue
            goal = " ".join(("!" if s < 0 else "") + name for s, name in
                            zip(signs, ("lit", "blue", "jam")) if s)
            candidates = [d for (p, j), d in distances.items()
                          if all(not s or (s > 0) == v
                                 for s, v in zip(signs, (p == 1, p == 2, j)))]
            yield _task(f"switch_{start}_{jam}_{key}_{i}", initial, goal,
                        min(candidates, default=None))


def workload(family, size, linked=False, bridge=False):
    """4 cases per family. Two negatives, then two positives. Equal-size paired models."""
    m = _model()
    _act(m, "prepare", "", "ready")
    if family == "permit":
        _act(m, "submit", "ready", "sent", "permit !blocked")
        rows = [("", "sent", None), ("permit blocked", "sent", None),
                ("permit", "sent", 2), ("ready permit", "sent", 1)]
        fix = "permit !blocked"
    elif family == "seal":
        _act(m, "unseal", "ready sealed", "!sealed", "!alarm valid")
        rows = [("sealed alarm valid", "!sealed", None), ("sealed", "!sealed", None),
                ("sealed valid", "!sealed", 2), ("sealed ready valid", "!sealed", 1)]
        fix = "valid !alarm"
    elif family == "exclusive":
        for dst in ("port", "starboard"):
            _act(m, "route_" + dst, "ready ticket", dst + " !ticket")
        rows = [("ticket", "port starboard", None), ("", "port", None),
                ("ticket", "starboard", 2), ("ticket ready", "port", 1)]
        fix = "ticket"
    elif family == "chain":
        _act(m, "clear", "ready", "!latched", "key")
        _act(m, "forward", "!latched", "done", "!offline")
        m.R_b["delivered"] = BoolPredicate("delivered", 1, ["terminal"])
        m.aliases["delivered"] = "done"
        rows = [("latched", "delivered", None), ("latched key offline", "delivered", None),
                ("latched key", "delivered", 3), ("", "delivered", 1)]
        fix = "key !offline"
    else:
        raise ValueError(family)
    for i in range(size):
        stamp, memo = f"stamp_{i}", f"memo_{i}"
        _literals(m, memo)
        _act(m, f"record_{i}", "!" + stamp, stamp + (" ready" if linked else " " + memo))
    if bridge:
        _act(m, "remedy", "", fix)
        lengths = {"permit": (3, 3), "seal": (3, 3), "exclusive": (4, 3), "chain": (4, 4)}
        rows[:2] = [(a, b, c) for (a, b, _), c in zip(rows[:2], lengths[family])]
    return m, [_task(f"{family}_{i}", *row) for i, row in enumerate(rows)]
