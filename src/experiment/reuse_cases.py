"""Fixed comparison for grouping, cross-version decisions and same-query resumption."""
from random import Random

from src.experiment.incremental_cases import Frame
from src.experiment.p1_cases import atoms
from src.experiment.terminal_cases import stream
from src.experiment.trigger_cases import grid


ARMS = ("auto", "bounded", "trigger", "terminal", "group", "reuse", "resume", "combined")
SEEDS = (9353, 9491, 9601, 9767, 9901, 10069, 10211, 10357)
DESIGNS = (("fan_in", 1201), ("wider", 1201), ("scatter", 1201), ("flip", 1201),
           ("deep", 1201), ("fan_out", 1201), ("pins16", 1000), ("pins17", 1000),
           ("many", 1000), ("gated", 384), ("mixed", 1500), ("packing", 1000))


def blocks():
    # Williams design for eight treatments. Every ordered neighbour pair occurs once.
    for i, seed in enumerate(SEEDS):
        yield seed, tuple(ARMS[(i + offset) % 8] for offset in (0, 1, 7, 2, 6, 3, 5, 4))


def workload(family, n, seed):
    if family not in ("scatter", "flip", "deep"):
        return stream(family, n, seed)
    scatter = family == "scatter"
    model, task = grid(seed, 80 if scatter else 64, 0 if scatter else 32, 1)
    names = [f"aux{i}" for i in range(224)]
    Random(seed).shuffle(names)
    sink, mid, end = names[192:195]
    if scatter:
        # Eighty disjoint leaves. No common destination for the grouped arm.
        task["init"] += atoms(", ".join(f"link {x} {y}" for x, y in
                                        zip(names[:80], names[80:160], strict=True)))
    if family == "deep":
        task["init"] += atoms(f"link {sink} {mid}, link {mid} {end}")
    target, = [p.args[0] for p in task["goal"] if not p.negated]
    start, = [p.args[0] for p in task["init"] if p.name == "seen" and not p.args[0].startswith("aux")]
    shortcut = f"link {start} {target}"
    edits = [("cold", "", "", None, None)]
    if family == "flip":
        out, block = f"link {sink} {target}", f"cut {sink} {target}"
        first = f"link {names[0]} {sink}"
        alt = f"link {names[0]} {mid}"
        edits += [
            ("negative", "", "", task["goal"] + atoms(f"!seen {sink}"), None),
            ("target", "", "", atoms(f"arrived {sink}"), 1),
            ("reset", "", "", task["goal"], None),
            ("open", out, "", None, 2),
            ("cut", block, "", None, None),
            ("forbid", "", block, task["goal"] + atoms(f"!seen {sink}"), None),
            ("permit", "", "", task["goal"], 2),
            ("close", "", out, None, None),
            ("move", alt, first, None, None),
            ("alternate", f"link {mid} {target}", "", None, 2),
            ("replace", f"{first}, {out}", f"{alt}, link {mid} {target}", None, 2),
            ("remove", "", out, None, None),
        ]
    else:
        for i in range(6):
            edits += [(f"on{i}", shortcut, "", None, 1), (f"off{i}", "", shortcut, None, None)]
    frames, facts, goal = [], list(task["init"]), task["goal"]
    for label, add, remove, replacement, answer in edits:
        update = dict(add=atoms(add), remove=atoms(remove))
        if replacement is not None:
            goal = update["goal"] = replacement
        for p in update["remove"]:
            facts.remove(p)
        for p in update["add"]:
            if p in facts:
                raise ValueError((label, p))
            facts.append(p)
        frames.append(Frame(label, dict(task, init=list(facts), goal=goal), update, answer))
    return model, frames
