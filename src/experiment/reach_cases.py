"""Task streams for bidirectional relevance. No planner imports."""
from itertools import permutations

from src.experiment.incremental_cases import Frame, LIMITS, SIZES, stream
from src.experiment.p1_cases import atoms, case
from src.experiment.transfer_cases import _action, _pred, _signal
from src.core import SemanticSignature

ARMS = ("backward", "rebuild", "delta")
BLOCKS = tuple(zip((3691, 3851, 4001, 4211, 4421, 4591), permutations(ARMS)))
FAMILIES = ("dormant", "ring", "outgoing", "packing")
BUDGETS = dict(LIMITS)
FORWARD_LIMIT = 40_000


def sequence(family, size, seed):
    """Use exactly the old boundary graph. z0 is isolated, z1 begins the side chain."""
    if family == "packing":
        return stream("packing", size, seed)
    if family not in FAMILIES or size < 10:
        raise ValueError((family, size))
    m, original = stream("signal", size, seed)
    task = original[0].task
    start, = [p.args[0] for p in task["init"] if p.name == "seen"]
    target, = [p.args[0] for p in task["goal"] if not p.negated]
    head, spare = original[1].update["add"][0].args
    next_site = {p.args[0]: p.args[1] for p in task["init"] if p.name == "link"}
    tail = head
    while tail in next_site:
        tail = next_site[tail]
    incoming = f"link {tail} {target}"
    cut = f"cut {tail} {target}"
    cycle = f"link {tail} {head}"
    seed_tail = f"seen {tail}"
    access = f"link {start} {tail}"
    block = f"cut {start} {tail}"
    shortcut = f"link {start} {target}"
    side = f"link {tail} {spare}"
    records = list(task["init"])
    rows = []

    def append(label, add="", remove="", length=None):
        for p in atoms(remove):
            records.remove(p)
        for p in atoms(add):
            if p in records:
                raise ValueError(label)
            records.append(p)
        rows.append(Frame(label, dict(task, init=list(records)),
                          dict(add=atoms(add), remove=atoms(remove)), length))

    if family == "outgoing":
        records += atoms(f"seen {head}")
    append("initial")
    if family == "dormant":
        append("attach", incoming)
        append("block", cut)
        append("repair", remove=cut)
        append("cycle", cycle)
        append("shortcut", shortcut, length=1)
        append("lose_shortcut", remove=shortcut)
        append("disconnect", remove=incoming)
        append("reconnect", incoming)
        append("open_ring", remove=cycle)
        append("block_again", cut)
        append("repair_again", remove=cut)
        append("restore", remove=incoming)
    elif family == "ring":
        append("attach", incoming)
        append("cycle", cycle)
        append("seed", seed_tail, length=1)
        append("two_sources", access, length=1)
        append("other_source", remove=seed_tail, length=2)
        append("cut_only_source", block)
        append("repair", remove=block, length=2)
        append("lose_entry", remove=access)
        append("reseed", seed_tail, length=1)
        append("isolate", remove=incoming)
        append("restore_edge", incoming, length=1)
        append("lose_seed", remove=seed_tail)
    else:
        # An active component with no route to the goal. Toggle a distant leaf.
        for i in range(6):
            append(f"extend{i}", side)
            append(f"shrink{i}", remove=side)
    return m, rows


def guarded():
    """A dynamic guard initially fails. Repair requires creating a missing precondition."""
    m = SemanticSignature(S_t={"object": None})
    _signal(m)
    _pred(m, "ready", "site")
    _pred(m, "tool", "site")
    _pred(m, "allowed", "site site")
    _action(m, "prepare", "x:site", "tool x", "ready x")
    _action(m, "repair", "x:site y:site", "allowed x y, ready x", "!cut x y")
    _action(m, "bridge", "x:site y:site", "allowed x y, ready x", "link x y")
    obj = "a:site b:site c:site"
    base = "seen a, link b c, allowed a b, cut a b"
    updates = (("initial", "", "", None), ("enable", "tool a", "", 5),
               ("unblock", "", "cut a b", 4), ("withdraw", "", "tool a", None),
               ("direct", "link a c", "", 1), ("block", "cut a c", "", None))
    rows = []
    init = atoms(base)
    for label, add, remove, length in updates:
        for p in atoms(remove):
            init.remove(p)
        init.extend(atoms(add))
        t = case("guarded", "", obj, "", "arrived c", length)
        task = {k: t[k] for k in ("name", "objects", "goal")}
        rows.append(Frame(label, dict(task, init=list(init)),
                          dict(add=atoms(add), remove=atoms(remove)), length))
    return m, rows
