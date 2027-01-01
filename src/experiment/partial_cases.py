"""Predeclared P2 local-transfer inputs. No solver or relevance code."""
from random import Random

from src.core import SemanticSignature
from src.experiment.p1_cases import case
from src.experiment.transfer_cases import _action, _pred, _rename, _signal

FAMILIES = ("signal", "locks", "packing")
SIZES = (10, 32, 100)
ARMS = ("bound", "rebuild", "reuse")
SEEDS = (311, 499, 643, 787, 919, 1123)
JOBS = ("seed", "grow", "blocked", "live")
CORE = {"signal": 8, "locks": 4, "packing": 8}
DEPTH = 14


def _path(m, n, mode):
    _signal(m)
    names = list("abcdefgh") + [f"z{i}" for i in range(n - 8)]
    facts = ["seen a"] + [f"link {x} {y}" for x, y in zip("abcdefg", "bcdefgh")]
    facts += [f"link z{i} z{i+1}" for i in range(1, n - 9)]
    if mode in ("live", "blocked"):
        # A new route around d. A blocked final edge can never fire.
        facts.extend(["link c z0", "link z0 e"])
        if mode == "blocked":
            facts.append("cut z0 e")
    if mode == "near":
        facts.append("link z0 e")
    return {x: "site" for x in names}, facts, "arrived h, !seen d", 7


def _locks(m, n, mode):
    m.S_t.update(door="object", slot="object", key="object", spare="key")
    for p, types in (("fits", "key door slot"), ("loaded", "key slot"),
                     ("sealed", "door"), ("jam", "key")):
        _pred(m, p, types)
    _action(m, "release", "k:key d:door s:slot", "sealed d, fits k d s, loaded k s",
            "!sealed d, !loaded k s", "!jam k")
    objects = dict(d="door", e="door", u="slot", k="key")
    objects.update({f"z{i}": "spare" for i in range(n - 4)})
    facts = ["fits k d u", "fits k e u", "sealed d", "sealed e", "loaded k u"]
    facts += [f"loaded z{i} u" for i in range(n - 4) if i or mode != "near"]
    if mode in ("live", "blocked", "near"):
        facts.append("fits z0 e u")
        if mode == "blocked":
            facts.append("jam z0")
    return objects, facts, "!sealed d, !sealed e", 2


def _packing(m, n, mode):
    m.S_t.update(rack="object", part="object", key="object")
    for p in ("approved", "checked", "packed"):
        _pred(m, p, "rack")
    _pred(m, "supports", "key rack")
    _pred(m, "charged", "key")
    _pred(m, "fault", "key")
    objects = dict(r="rack", k="key")
    initial = ["supports k r", "charged k"]
    finish = ["approved r", "checked r"]
    for i in range(6):
        objects[f"p{i}"] = "part"
        _pred(m, f"slot{i}", "part rack")
        _pred(m, f"made{i}", "rack")
        initial.append(f"slot{i} p{i} r")
        _action(m, f"prepare{i}", "x:part r:rack", f"slot{i} x r, !made{i} r", f"made{i} r")
        finish.append(f"made{i} r")
    for name in ("approved", "checked"):
        _action(m, "mark_" + name, "k:key r:rack", "charged k, supports k r",
                f"!charged k, {name} r", "!fault k")
    _action(m, "finish", "r:rack", ", ".join(finish), "packed r")
    for i in range(n - 8):
        objects[f"z{i}"] = "key"
        if i or mode != "near":
            initial.append(f"charged z{i}")
    if mode in ("live", "blocked", "near"):
        initial.append("supports z0 r")
        if mode == "blocked":
            initial.append("fault z0")
    return objects, initial, "packed r", 9


def workload(family, size, seed, jobs=JOBS):
    """Only the inputs vary. All tasks in a stream share one model, with freshly shuffled names."""
    rng = Random(seed)
    tasks = []
    for job in jobs:
        m = SemanticSignature(S_t={"object": None})
        n = {"seed": 10, "shrink": CORE[family]}.get(job, size)
        objects, facts, goal, moves = {"signal": _path, "locks": _locks, "packing": _packing}[family](m, n, job)
        t = case("query", "", " ".join(f"{x}:{typ}" for x, typ in objects.items()),
                 ", ".join(facts), goal, moves if job == "live" else None)
        pool = [f"o{len(tasks)}_{i}" for i in range(n)]
        rng.shuffle(pool)
        tasks.append(_rename(t, dict(zip(objects, pool)), rng))
    return m, tasks


def attachments():
    """All 2^8 possible directed connections between one new site and a four-site path."""
    m = SemanticSignature(S_t={"object": None})
    _signal(m)
    start = "seen a, link a b, link b c, link c d"
    objs = "a:site b:site c:site d:site"
    goal = "arrived d, !seen b"
    seed = case("query", "", objs, start, goal, None)
    for mask in range(256):
        extra = [f"link {x} z" for i, x in enumerate("abcd") if mask & (1 << i)]
        extra += [f"link z {x}" for i, x in enumerate("abcd") if mask & (16 << i)]
        # Without touching b, a route must begin at a and take the new edge to z.
        length = (2 if mask & 128 else 3 if mask & 64 else None) if mask & 1 else None
        yield m, seed, case("query", "", objs + " z:site", ", ".join([start] + extra), goal, length)
