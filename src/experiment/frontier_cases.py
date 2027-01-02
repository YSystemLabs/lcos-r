"""Paired follow-up on a shared intermediate site. No solver imports."""
from random import Random

from src.experiment.p1_cases import atoms
from src.experiment.reuse_cases import workload as original
from src.experiment.trigger_cases import _frames, grid

ARMS = ("auto", "combined", "merge", "carry")
SEEDS = (10513, 10657, 10789, 10939, 11093, 11213, 11369, 11503)
DESIGNS = (("deep", 1201), ("bridge", 1201), ("flip", 1201), ("depth9", 1201),
           ("fan_in", 1201), ("wider", 1201), ("scatter", 1201), ("mixed", 1500), ("pins17", 1000))


def blocks():
    for i, seed in enumerate(SEEDS):
        yield seed, tuple(ARMS[(i + j) % 4] for j in (0, 1, 3, 2))


def workload(family, size, seed):
    if family not in ("bridge", "depth9"):
        return original(family, size, seed)
    model, task = grid(seed, 64, 32, 1)
    names = [f"aux{i}" for i in range(224)]
    Random(seed).shuffle(names)
    chain = names[192:202 if family == "depth9" else 195]
    target = next(p.args[0] for p in task["goal"] if not p.negated)
    first = next(p.args[0] for p in task["init"] if p.name == "seen" and not p.args[0].startswith("aux"))
    task["init"] += atoms(", ".join(f"link {u} {v}" for u, v in zip(chain, chain[1:])))
    direct = f"link {first} {target}"
    edits = [("cold", "", "", None)]
    if family == "depth9":
        for i in range(6):
            edits.extend(((f"on{i}", direct, "", 1), (f"off{i}", "", direct, None)))
    else:
        hub, mid, tail = chain
        finish = f"link {tail} {target}"
        cycle = f"link {mid} {hub}"
        cut = f"cut {hub} {mid}"
        all_but_one = ", ".join(f"seen {x}" for x in names[:31])
        last, replacement = f"seen {names[31]}", f"seen {names[1]}"
        edits += [
            ("exit", finish, "", 4), ("block", cut, "", None), ("release", "", cut, 4),
            ("cycle", cycle, "", 4), ("one_origin", "", all_but_one, 4),
            ("no_origin", "", last, None), ("other_origin", replacement, "", 4),
            ("shortcut", direct, "", 1), ("closed", "", f"{finish}, {direct}", None),
            ("reopen", finish, "", 4), ("swap", last, replacement, 4),
            ("restore", all_but_one, cycle, 4),
        ]
    return model, _frames(task, edits)
