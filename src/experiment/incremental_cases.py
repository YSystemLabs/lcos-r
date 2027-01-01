"""Immutable experimental design. No planner imports or timing labels in updates."""
from dataclasses import dataclass
from random import Random

from src.core import SemanticSignature
from src.experiment.p1_cases import atoms, case
from src.experiment.partial_cases import _packing, _path
from src.experiment.transfer_cases import _rename

ARMS = ("full", "input", "source", "both", "fresh")
SEEDS = (2237, 2341, 2531, 2683, 2797, 2903, 3061, 3167, 3323, 3491)
SIZES = (10, 100, 1000)
FAMILIES = ("signal", "packing")
LIMITS = dict(max_depth=14, instance_limit=50000, nodes_limit=50000,
              verification_limit=200000, timeout_ms=30000)


def blocks():
    for i, seed in enumerate(SEEDS):
        k = i % len(ARMS)
        order = ARMS[k:] + ARMS[:k]
        yield seed, order if i < len(ARMS) else order[::-1]


# (label, add, remove, replacement goal or None, minimum steps or None)
EDITS = {
    "signal": (
        ("noise", "cut z1 z0", "", None, None),
        ("first_edge", "link c z0", "", None, None),
        ("blocked", "link z0 e, cut z0 e", "", None, None),
        ("repair", "", "cut z0 e", None, 7),
        ("disconnect", "", "link c z0", None, None),
        ("relax", "", "", "arrived h", 7),
        ("alternate", "link a z0", "", None, 5),
        ("shortcut", "link z0 h", "", None, 2),
        ("cut_shortcut", "cut z0 h", "", None, 5),
        ("cut_alternate", "", "link z0 e", None, 7),
        ("forbid", "", "", "arrived h, !seen d", None),
        ("reopen", "", "cut z0 h", None, 2),
    ),
    "packing": (
        ("noise", "fault z1", "", None, None),
        ("fault", "fault z0", "", None, None),
        ("blocked", "supports z0 r", "", None, None),
        ("repair", "", "fault z0", None, 9),
        ("discharge", "", "charged z0", None, None),
        ("recharge", "charged z0", "", None, 9),
        ("remove_slot", "", "slot2 p2 r", None, None),
        ("restore_slot", "slot2 p2 r", "", None, 9),
        ("remove_support", "", "supports z0 r", None, None),
        ("swap", "supports z0 r", "supports k r", None, None),
        ("restore", "supports k r", "", None, 9),
        ("disable", "fault k", "", None, None),
    ),
}


@dataclass
class Frame:
    label: str
    task: dict
    update: dict
    length: int | None

    def expected(self):
        return dict(self.task, expected_status="unsolvable" if self.length is None else "verified",
                    expected_length=self.length)


def stream(family, size, seed, *, background=True):
    """Author a full snapshot and an explicit edit separately at each revision."""
    if size < 10:
        raise ValueError(size)
    model = SemanticSignature(S_t={"object": None})
    build = {"signal": _path, "packing": _packing}[family]
    objects, initial, goal, _ = build(model, size, "grow")
    if not background:
        initial = [f for f in initial if not f.startswith(("link z", "charged z")) or f == "charged z0"]
    rng = Random(seed)
    pool = [f"o{i}" for i in range(size)]
    rng.shuffle(pool)
    names = dict(zip(objects, pool, strict=True))
    typed = " ".join(f"{x}:{t}" for x, t in objects.items())

    def renamed(value):
        terms = atoms(value)
        for p in terms:
            p.args = [names[x] for x in p.args]
        return terms

    def snapshot():
        t = _rename(case("query", "", typed, ", ".join(initial), goal, None), names, rng)
        return {k: t[k] for k in ("name", "objects", "init", "goal")}

    rows = [Frame("initial", snapshot(), {}, None)]
    for label, add, remove, replacement, length in EDITS[family]:
        if remove:
            for item in remove.split(", "):
                initial.remove(item)
        if add:
            initial.extend(add.split(", "))
        update = dict(add=renamed(add), remove=renamed(remove))
        if replacement is not None:
            goal = replacement
            update["goal"] = renamed(goal)
        rows.append(Frame(label, snapshot(), update, length))
    return model, rows
