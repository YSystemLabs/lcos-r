"""Frozen inputs. The task generator never supplies a correspondence to a planner."""
from copy import deepcopy
from itertools import product
from random import Random

from src.core import ActionTemplate, BoolPredicate, Constraint, SemanticSignature, TypedParam
from src.experiment.p1_cases import atoms, case
from src.experiment.p2x_cases import versions

FAMILIES = ("signal", "hands", "locks")
MODES = ("renamed", "permuted", "fixed", "novel")
ARMS = ("flush", "keep", "transfer")
SEEDS = (197, 421, 613, 809, 1021, 1259)
DEPTH = 12


def _pred(m, name, types):
    t = types.split()
    m.R_b[name] = BoolPredicate(name, len(t), t)


def _action(m, name, params, pre, effect, guard=""):
    ps = [TypedParam(*p.split(":")) for p in params.split()]
    m.A_t[name] = ActionTemplate(name, ps, atoms(pre), atoms(effect))
    if guard:
        key = name + "_guard"
        m.C_t[key] = Constraint(key, [name], atoms(guard))


def _signal(m):
    m.S_t["site"] = "object"
    for n in ("seen", "arrived"):
        _pred(m, n, "site")
    m.aliases["arrived"] = "seen"
    for n in ("link", "cut"):
        _pred(m, n, "site site")
    _action(m, "relay", "x:site y:site", "seen x, link x y", "seen y", "!cut x y")

    def cycle(groups):
        return ", ".join(f"link {x} {y}" for g in groups.split()
                         for x, y in zip(g, g[1:] + g[:1]))

    rows = [("seen a, " + cycle(g), "arrived d", dist)
            for g, dist in [("abc def", None), ("ab cdef", None), ("abcdef", 3), ("adcbef", 1)]]
    return " ".join(f"{x}:site" for x in "abcdef"), rows, ("y:site", "seen y"), (2, 2, 2, 1)


def _hands(m):
    m.S_t.update(agent="object", item="object", surface="object")
    for name, types in [("holding", "agent item"), ("hand_free", "agent"),
                        ("reachable", "agent object"), ("on", "item surface"), ("jam", "item")]:
        _pred(m, name, types)
    _action(m, "pick", "r:agent x:item s:surface",
            "on x s, hand_free r, reachable r x", "!on x s, !hand_free r, holding r x", "!jam x")
    common = "reachable p a, reachable p b, reachable q c, reachable q d, on b u, on c v"
    one = common + ", on a u, on d v"
    two = common + ", on a v, on d u"
    rows = [(one, "holding p c, !on c v", None), (two, "holding p c, !on c v", None),
            (one, "holding p a, !on a u", 1), (two, "holding q c, !on c v", 1)]
    objects = "p:agent q:agent a:item b:item c:item d:item u:surface v:surface"
    return objects, rows, ("r:agent x:item", "reachable r x"), (3, 3, 1, 1)


def _locks(m):
    m.S_t.update(key="object", door="object", slot="object")
    for name, types in [("fits", "key door slot"), ("loaded", "key slot"),
                        ("sealed", "door"), ("jam", "slot")]:
        _pred(m, name, types)
    _action(m, "release", "k:key d:door s:slot", "loaded k s, fits k d s, sealed d",
            "!sealed d, !loaded k s", "!jam s")
    common = "loaded k u, loaded l v, loaded m w, sealed d, sealed e, sealed f, fits m f w"
    rows = [(common + f", fits k d {s}, fits l e {t}", "!sealed d", length)
            for s, t, length in (("v", "v", None), ("v", "u", None),
                                 ("u", "v", 1), ("u", "u", 1))]
    objects = "k:key l:key m:key d:door e:door f:door u:slot v:slot w:slot"
    return objects, rows, ("d:door", "!sealed d"), (2, 2, 1, 1)


def _rename(t, names, rng):
    task = deepcopy(t)
    pairs = [(names[x], typ) for x, typ in task["objects"].items()]
    rng.shuffle(pairs)
    task["objects"] = dict(pairs)
    for group in ("init", "goal"):
        for literal in task[group]:
            literal.args = [names[x] for x in literal.args]
        rng.shuffle(task[group])
    return task


def stream(family, mode, seed):
    """12 revisions. At revision 5 a previously unreachable guard becomes satisfiable."""
    if mode not in MODES:
        raise ValueError(mode)
    rng = Random(seed)
    m = SemanticSignature(S_t={"object": None, "panel": "object"})
    for n in ("ticket", "note", "flag0", "flag1", "flag2", "flag3"):
        _pred(m, n, "panel")
    obj, rows, bridge, solved = {"signal": _signal, "hands": _hands, "locks": _locks}[family](m)
    for v in range(12):
        if v % 2:
            _action(m, "log", "h:panel", "", "note h")
        else:
            m.A_t.pop("log", None)
        if v == 4:
            _action(m, "bridge", "h:panel " + bridge[0], "ticket h", bridge[1])
        if v == 5:
            _action(m, "issue", "h:panel", "", "ticket h")
        if v == 6:
            del m.A_t["issue"]
        if v == 7:
            del m.A_t["bridge"]
        tasks = []
        for i, (initial, goal, length) in enumerate(rows):
            if mode == "novel":
                initial += "".join(f", flag{j} h" for j in range(4) if v & (1 << j))
            t = case("query", "", obj + " h:panel", initial, goal, solved[i] if v == 5 else length)
            old = list(t["objects"])
            new = old.copy()
            if mode in ("renamed", "novel"):
                new = [f"o{v}_{i}_{j}" for j in range(len(old))]
            if mode != "fixed":
                rng.shuffle(new)
            tasks.append(_rename(t, dict(zip(old, new)), rng))
        yield v, deepcopy(m), tasks


def renamed_prior(width):
    """Repeat the earlier all-renamed control, including the 14 reversals."""
    for v, (label, m, tasks) in enumerate(versions(width)):
        yield label, m, [_rename(t, {"x": f"obj_{v}"}, Random(v)) for t in tasks]


def graphs():
    """All labelled loop-free directed graphs of order four. Compute distance by layers."""
    m = SemanticSignature(S_t={"object": None})
    _signal(m)
    edges = [(x, y) for x, y in product("abcd", repeat=2) if x != y]
    for mask in range(1 << len(edges)):
        links = [(x, y) for i, (x, y) in enumerate(edges) if mask & (1 << i)]
        start = "seen a" + "".join(f", link {x} {y}" for x, y in links)
        layer, found = {"a"}, None
        for length in range(1, 4):
            layer = {y for x, y in links if x in layer}
            if "d" in layer:
                found = length
                break
        yield m, case("query", "", "a:site b:site c:site d:site", start, "arrived d", found)
