"""Follow-up to the active but terminal branches in the trigger sweep."""
from itertools import permutations

from src.experiment.incremental_cases import Frame
from src.experiment.p1_cases import atoms
from src.experiment.trigger_cases import _frames, grid, workload

ARMS = ("auto", "trigger", "terminal")
BLOCKS = tuple(zip((8231, 8423, 8597, 8761, 8999, 9181), permutations(ARMS)))
DESIGNS = (("fan_in", 1201), ("fan_out", 1201), ("reopen", 1201), ("wider", 1201),
           ("pulse", 1201), ("many", 1000), ("pins17", 1000), ("gated", 384), ("mixed", 1500))


def stream(family, n, seed):
    if family not in ("fan_in", "fan_out", "reopen", "wider"):
        return workload(family, n, seed)
    count, degree = {"fan_in": (16, 1), "fan_out": (1, 16), "reopen": (8, 1),
                     "wider": (32, 1)}[family]
    m, task = grid(seed, 64, count, degree)
    g, = [p.args[0] for p in task["goal"] if not p.negated]
    sink = next(p.args[1] for p in task["init"] if p.name == "link" and p.args[0].startswith("aux"))
    first = next(p.args[0] for p in task["init"] if p.name == "seen" and not p.args[0].startswith("aux"))
    direct = f"link {first} {g}"
    if family != "reopen":
        # Shortcuts change the answer. All side branches remain disconnected.
        edits = [("cold", "", "", None)]
        for i in range(6):
            edits += [(f"on{i}", direct, "", 1), (f"off{i}", "", direct, None)]
        return m, _frames(task, edits)

    # Do not assume the current dead end will stay terminal. A goal-only edit,
    # the first outgoing edge and the last deletion must all be visible.
    exit_edge, cut = f"link {sink} {g}", f"cut {sink} {g}"
    toward = f"arrived {sink}"
    old_goal = task["goal"]
    facts, goal = list(task["init"]), old_goal
    frames = []
    for label, add, remove, target, answer in (
        ("cold", "", "", None, None), ("retarget", "", "", atoms(toward), 1),
        ("revert", "", "", old_goal, None), ("open", exit_edge, "", None, 2),
        ("blocked", cut, "", None, None), ("clear", "", cut, None, 2),
        ("last", "", exit_edge, None, None), ("restore", exit_edge, "", None, 2),
        ("shorter", direct, "", None, 1), ("longer", "", direct, None, 2),
        ("closed", "", exit_edge, None, None), ("goal_only", "", "", atoms(toward), 1),
        ("back", "", "", old_goal, None),
    ):
        change = dict(add=atoms(add), remove=atoms(remove))
        if target is not None:
            goal = change["goal"] = target
        for p in change["remove"]:
            facts.remove(p)
        facts.extend(change["add"])
        frames.append(Frame(label, dict(task, init=list(facts), goal=goal), change, answer))
    return m, frames
