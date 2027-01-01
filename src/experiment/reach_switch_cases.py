"""Supplementary switching inputs fixed after the main cost comparison."""
from itertools import permutations

from src.experiment.incremental_cases import Frame, stream
from src.experiment.p1_cases import atoms
from src.experiment.reach_cases import FAMILIES, sequence

ARMS = ("backward", "delta", "auto")
BLOCKS = tuple(zip((4783, 4933, 5113, 5261, 5449, 5623), permutations(ARMS)))
DESIGNS = tuple((f, 1000) for f in FAMILIES) + (("mixed", 257), ("mixed", 1500))


def workload(family, size, seed):
    if family != "mixed":
        return sequence(family, size, seed)
    m, rows = stream("signal", size, seed)
    task = rows[0].task
    head, spare = rows[1].update["add"][0].args
    start, = [p.args[0] for p in task["init"] if p.name == "seen"]
    goal, = [p.args[0] for p in task["goal"] if not p.negated]
    successors = {p.args[0]: p.args[1] for p in task["init"] if p.name == "link"}
    tail = head
    while tail in successors:
        tail = successors[tail]
    leaf, attach = f"link {tail} {spare}", f"link {tail} {goal}"
    entry, direct = f"link {start} {tail}", f"link {start} {goal}"
    cycle, cut = f"link {tail} {head}", f"cut {tail} {goal}"
    front, back = f"seen {head}", f"seen {tail}"
    facts = task["init"] + atoms(front)
    frames = []
    changes = [
        ("initial", "", "", None),
        ("leaf", leaf, "", None),
        ("switch", attach, f"{front}, {leaf}", None),
        ("cycle", cycle, "", None),
        ("awaken", back, "", 1),
        ("redundant", entry, "", 1),
        ("alternate", "", back, 2),
        ("isolate", "", f"{entry}, {attach}", None),
        ("irrelevant_seed", front, "", None),
        ("blocked_switch", f"{attach}, {cut}", front, None),
        ("unblock", "", cut, None),
        ("direct", direct, "", 1),
        ("withdraw", "", direct, None),
    ]
    for label, add, remove, length in changes:
        for p in atoms(remove):
            facts.remove(p)
        facts.extend(atoms(add))
        frames.append(Frame(label, dict(task, init=list(facts)), dict(add=atoms(add), remove=atoms(remove)),
                            length))
    return m, frames
