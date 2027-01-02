"""Inputs fixed before implementing the static trigger index. No planner imports."""
from random import Random

from src.core import SemanticSignature
from src.experiment.incremental_cases import Frame
from src.experiment.p1_cases import atoms
from src.experiment.reach_budget_cases import inputs
from src.experiment.transfer_cases import _action, _pred

ARMS = ("backward", "auto", "bounded", "rescan", "trigger")
SEEDS = (6823, 6947, 7121, 7331, 7451, 7591, 7717, 7877, 8089, 8191)
DESIGNS = (("many", 1000), ("pulse", 1201), ("isolated", 4096), ("gated", 384),
           ("dormant", 1000), ("pins16", 1000), ("pins17", 1000), ("mixed", 1500),
           ("packing", 1000))
# All unused slots and sinks stay in the object set.
GRID = ((0, 0, 0), (8, 0, 0), (64, 0, 0), (192, 0, 0), (64, 1, 1),
        (64, 4, 1), (64, 16, 1), (64, 64, 1), (64, 1, 4), (64, 1, 16), (64, 1, 32))


def blocks():
    # Balanced position and immediate predecessor across the ten runs.
    for i, seed in enumerate(SEEDS):
        order = tuple(ARMS[(j + i) % 5] for j in (0, 1, 4, 2, 3))
        yield seed, order if i < 5 else order[::-1]


def _frames(task, changes):
    init = list(task["init"])
    frames = []
    for label, add, remove, minimum in changes:
        old, new = atoms(remove), atoms(add)
        for p in old:
            init.remove(p)
        for p in new:
            if p in init:
                raise ValueError((label, p))
            init.append(p)
        frames.append(Frame(label, dict(task, init=list(init)), dict(add=new, remove=old), minimum))
    return frames


def pulse(n, seed, count):
    # Keep the unreachable chain attached on every request. Two switches at the same
    # origin make the first/last edge cases distinct from degree 1 -> 2 -> 1.
    m, base = inputs("dormant", n - count - 2, seed)
    task = base[1].task
    g, = [p.args[0] for p in task["goal"] if not p.negated]
    pool = [f"aux{i}" for i in range(count + 2)]
    Random(seed).shuffle(pool)
    a, b, *tips = pool
    s = tips[0]
    task = dict(task, objects={**task["objects"], **dict.fromkeys(pool, "site")},
                init=task["init"] + atoms(", ".join(f"seen {x}" for x in tips) +
                                          f", link {a} {g}, link {b} {g}"))
    x, y, direct = f"link {s} {a}", f"link {s} {b}", f"link {s} {g}"
    cut, signal = f"cut {s} {b}", f"seen {s}"
    return m, _frames(task, (
        ("cold", "", "", None), ("first", x, "", 2), ("second", y, "", 2),
        ("keep_one", "", x, 2), ("last", "", y, None),
        ("blocked", f"{y}, {cut}", "", None), ("open", "", cut, 2),
        ("no_seed", "", signal, None), ("swap", f"{signal}, {x}", y, 2),
        ("shorter", direct, "", 1), ("withdraw", "", direct, 2),
        ("sleep", "", x, None), ("revive", y, "", 2)))


def gated(n, seed):
    """Moving energy consumes the origin. A static join and repeated variable guard it."""
    m = SemanticSignature(S_t={"object": None, "cell": "object"})
    _pred(m, "energy", "cell")
    for p in ("lane", "permit", "test", "stop"):
        _pred(m, p, "cell cell")
    _action(m, "move", "x:cell y:cell", "energy x, lane x y, permit x y",
            "!energy x, energy y", "test x x, !stop x y")
    names = [f"v{i}" for i in range(n)]
    Random(seed).shuffle(names)
    a, b, g, u, v, *rest = names
    tips, chain = rest[:96], rest[96:]
    init = [f"energy {a}", f"test {a} {b}", f"lane {a} {b}", f"permit {a} {b}"]
    # Empty static join for one half. Only off-diagonal test rows for the rest.
    for i, x in enumerate(tips):
        y, z = (v, x) if i % 2 else (u, u)
        init.extend((f"energy {x}", f"lane {x} {u}", f"permit {x} {y}", f"test {x} {z}"))
    for x, y in [*zip(chain, chain[1:] + [g]), (b, g)]:
        init.extend((f"lane {x} {y}", f"permit {x} {y}", f"test {x} {x}"))
    task = dict(name="gated", objects=dict.fromkeys(names, "cell"), init=atoms(", ".join(init)),
                goal=atoms(f"energy {g}"))
    match, halt, permission = f"test {a} {a}", f"stop {a} {b}", f"permit {a} {b}"
    lane, allow = f"lane {a} {g}", f"permit {a} {g}"
    return m, _frames(task, (
        ("cold", "", "", None), ("diagonal", match, "", 2),
        ("block", halt, "", None), ("clear", "", halt, 2),
        ("detach", "", permission, None), ("different_y", allow, "", None),
        ("join", lane, "", 1), ("both", permission, "", 1),
        ("remove_short", "", lane, 2), ("lose_test", "", match, None),
        ("restore", match, "", 2), ("swap", lane, permission, 1),
        ("no_license", "", allow, None)))


def grid(seed, count, active, degree):
    m, base = inputs("dormant", 1201 - 224, seed)
    names = [f"aux{i}" for i in range(224)]
    Random(seed).shuffle(names)
    tips, sinks = names[:192], names[192:]
    extra = [f"seen {x}" for x in tips[:count]]
    extra += [f"link {x} {y}" for x in tips[:active] for y in sinks[:degree]]
    task = base[1].task
    return m, dict(task, objects={**task["objects"], **dict.fromkeys(names, "site")},
                   init=task["init"] + atoms(", ".join(extra)))


def workload(family, n, seed):
    if family == "pulse":
        return pulse(n, seed, 192)
    if family == "isolated":
        return pulse(n, seed, n - 130)
    if family == "gated":
        return gated(n, seed)
    return inputs(family, n, seed)
