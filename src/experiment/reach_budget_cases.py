"""Follow-up workloads for the 16/17 boundary and limited positive propagation."""
from itertools import permutations

from src.experiment.incremental_cases import Frame
from src.experiment.p1_cases import atoms
from src.experiment.reach_switch_cases import workload

ARMS = ("backward", "auto", "bounded")
BLOCKS = tuple(zip((5903, 6073, 6203, 6353, 6551, 6701), permutations(ARMS)))
DESIGNS = (("pins16", 1000), ("pins17", 1000), ("pins64", 1000), ("pins17", 3000),
           ("dormant", 1000), ("ring", 1000), ("outgoing", 1000), ("packing", 1000),
           ("mixed", 1500), ("many", 1000))
PROPAGATION_CAP = 64


def inputs(family, n, seed):
    many = family == "many"
    if not many and not family.startswith("pins"):
        return workload(family, n, seed)
    # Exactly the same sites for 16/17/64. Only one edge changes between 16 and 17.
    m, rows = workload("dormant" if many else "outgoing", n - 64, seed)
    goal, = [p.args[0] for p in rows[0].task["goal"] if not p.negated]
    extra = {f"tip{i}": "site" for i in range(64)}
    if many:
        facts = atoms(", ".join(f"seen {x}" for x in extra))
    else:
        facts = atoms(", ".join(f"link tip{i} {goal}" for i in range(int(family[4:]) - 7)))
    return m, [Frame(row.label, dict(row.task, objects={**row.task["objects"], **extra},
                                      init=row.task["init"] + facts), row.update, row.length)
               for row in rows]
