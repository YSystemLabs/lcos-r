"""Frozen P2 follow-up inputs and hand labels. No import of a solver or a cache."""
from copy import deepcopy
from itertools import product

from src.core import ActionTemplate, BoolPredicate, Constraint, SemanticSignature, TypedParam
from src.experiment.p1_cases import atoms, case

FAMILIES = ("dispatch", "valve", "grip")
MODES = ("free", "linked", "locked", "shared", "delayed")
SIZES = (2, 5, 8)
ROUTES = ("bound", "local", "auto")
UPDATES = ("flush", "keep", "both")
WIDTHS = (0, 5)
LOADS = (1, 6, 24)
BLOCKS = 6
DEPTH = 12


def _declare(m, name, types):
    m.R_b[name] = BoolPredicate(name, len(types.split()), types.split())


def _act(m, name, parameters, pre, effects, guard=""):
    params = [TypedParam(*token.split(":")) for token in parameters.split()]
    m.A_t[name] = ActionTemplate(name, params, atoms(pre), atoms(effects))
    if guard:
        key = name + "_guard"
        m.C_t[key] = Constraint(key, [name], atoms(guard))


def designs():
    return product(FAMILIES, MODES, SIZES)


def routing(family, mode, size):
    """One station template has many bindings. Every cell has two negatives and two positives."""
    m = SemanticSignature(S_t={"object": None, "item": "object", "control": "object",
                               "station": "object", "agent": "object", "surface": "object"})
    for n in ("ready", "ticket", "enabled"):
        _declare(m, n, "control")
    for n in ("online", "marked", "memo"):
        _declare(m, n, "station")
    _act(m, "start", "c:control", "", "ready c")
    objects = "c:control x:item y:item"
    initial = []
    if family == "dispatch":
        for n in ("permit", "veto", "sent"):
            _declare(m, n, "item")
        _act(m, "ship", "c:control x:item", "ready c", "sent x", "permit x, !veto x")
        initial.append("permit y")
        rows = [("", "sent x", None), ("permit x, veto x", "sent x", None),
                ("permit x", "sent x", 2), ("permit x, ready c", "sent x", 1)]
    elif family == "valve":
        _declare(m, "sealed", "item")
        _declare(m, "key", "control")
        _act(m, "release", "c:control x:item", "ready c, sealed x", "!sealed x, !key c", "key c")
        initial.extend(["sealed x", "sealed y"])
        rows = [("", "!sealed x", None), ("key c", "!sealed x, !sealed y", None),
                ("key c", "!sealed x", 2), ("ready c, key c", "!sealed y", 1)]
    elif family == "grip":
        objects += " r:agent d:surface"
        for n, types in (("on", "item surface"), ("hand_free", "agent"),
                         ("holding", "agent item"), ("reachable", "agent object")):
            _declare(m, n, types)
        _act(m, "pick", "c:control r:agent x:item d:surface",
             "ready c, hand_free r, on x d, reachable r x", "holding r x, !hand_free r, !on x d")
        initial.extend(["on x d", "on y d", "reachable r y"])
        rows = [("", "holding r x", None), ("reachable r x", "holding r x, holding r y", None),
                ("reachable r x", "holding r x, !on x d", 2), ("ready c", "holding r y", 1)]
    else:
        raise ValueError(family)

    if mode not in MODES:
        raise ValueError(mode)
    for i in range(size):
        objects += f" s{i}:station"
        if mode != "locked":
            initial.append(f"online s{i}")
    pre = "!marked s, online s"
    effect = "marked s, " + ("ready c" if mode == "linked" else "memo s")
    if mode == "shared":
        initial.append("ticket c")
        pre += ", ticket c"
        effect += ", !ticket c"
    if mode == "delayed":
        pre += ", enabled c"
        _act(m, "wake", "c:control", "", "enabled c")
    _act(m, "log", "s:station c:control", pre, effect)
    return m, [case(f"job_{i}", "", objects, ", ".join(initial + [extra]), goal, length)
               for i, (extra, goal, length) in enumerate(rows)]


def versions(width):
    """Six lanes. The fifth index (lane 5) can accumulate independent preparation flags."""
    m = SemanticSignature(S_t={"object": None, "unit": "object", "eligible": "unit",
                               "panel": "eligible"})
    for n in ("decor", "display", "ticket"):
        _declare(m, n, "unit")
    m.aliases["display"] = "done_0"
    for i in range(6):
        for n in ("part", "permit", "deny", "done"):
            _declare(m, f"{n}_{i}", "unit")
        _act(m, f"prep_{i}", "x:eligible", "", f"part_{i} x")
        _act(m, f"finish_{i}", "x:unit", f"part_{i} x", f"done_{i} x",
             f"permit_{i} x, !deny_{i} x")
    for j in range(width):
        _declare(m, f"stamp_{j}", "unit")
        _act(m, f"record_{j}", "x:eligible", f"!stamp_{j} x", f"stamp_{j} x, part_5 x")

    def snapshot(label, lengths):
        return label, deepcopy(m), [case(f"lane_{i}", "", "x:panel", "",
                                         ("display" if i == 0 else f"done_{i}") + " x",
                                         lengths.get(i)) for i in range(6)]

    yield snapshot("base", {})
    _act(m, "ping", "x:unit", "", "decor x")
    yield snapshot("irrelevant", {})
    m.A_t["ping"].effects = atoms("permit_0 x")
    yield snapshot("supply", {0: 3})
    del m.A_t["ping"]
    yield snapshot("withdraw", {})
    m.C_t["finish_1_guard"].requires = atoms("!deny_1 x")
    yield snapshot("relax", {1: 2})
    _act(m, "direct", "x:unit", "", "done_2 x")
    yield snapshot("shortcut", {1: 2, 2: 1})
    m.A_t["direct"].effects = atoms("permit_3 x")
    yield snapshot("retarget", {1: 2, 3: 3})
    del m.A_t["prep_3"]
    yield snapshot("remove_prep", {1: 2})
    m.S_t["panel"] = "unit"
    yield snapshot("narrow", {})
    m.S_t["panel"] = "eligible"
    yield snapshot("restore", {1: 2})
    m.aliases["display"] = "done_1"
    yield snapshot("redirect", {0: 2, 1: 2})
    m.aliases["display"] = "done_0"
    yield snapshot("reset_alias", {1: 2})
    _act(m, "grant", "x:unit", "ticket x", "permit_4 x")
    yield snapshot("new_dependency", {1: 2})
    _act(m, "issue", "x:unit", "", "ticket x")
    yield snapshot("supply_dependency", {1: 2, 4: 4})
    m.C_t["finish_1_guard"].requires = atoms("permit_1 x, !deny_1 x")
    yield snapshot("tighten", {4: 4})
    del m.A_t["issue"]
    yield snapshot("revoke", {})


def requests(tasks, count):
    return [tasks[i % len(tasks)] for i in range(count)]
