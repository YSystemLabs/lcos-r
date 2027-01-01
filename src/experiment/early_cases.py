"""P2 early grounding. Frozen inputs, expected lengths and arm orders only."""
from itertools import permutations
from random import Random

from src.core import SemanticSignature
from src.experiment.p1_cases import case
from src.experiment.partial_cases import _packing, _path
from src.experiment.transfer_cases import _rename

ARMS = ("product", "join", "early")
BLOCKS = tuple(zip((1373, 1511, 1609, 1747, 1913, 2029), permutations(ARMS)))
SIZES = (10, 100, 1000)
JOBS = {"signal": ("fixed_no", "fixed_yes", "blocked", "live", "shortcut"),
        "packing": ("fixed_no", "blocked", "live")}
LIMITS = dict(max_depth=14, instance_limit=50000, nodes_limit=50000,
              verification_limit=200000, timeout_ms=30000)


def workload(family, size, seed, jobs=None):
    """Eight useful objects on fixed inputs. The shortcut must beat the original plan."""
    if size < 10:
        raise ValueError(size)
    rng = Random(seed)
    tasks = []
    for job in JOBS[family] if jobs is None else jobs:
        if job not in JOBS[family] and (family, job) != ("signal", "incoming"):
            raise ValueError(job)
        model = SemanticSignature(S_t={"object": None})
        build = {"signal": _path, "packing": _packing}[family]
        obj, facts, goal, steps = build(model, size, job)
        length = steps if job == "live" else None
        if job in ("fixed_yes", "shortcut", "incoming"):
            goal, length = "arrived h", 7
        if job == "shortcut":
            facts.extend(("link a z0", "link z0 h"))
            length = 2
        if job == "incoming":
            # The entire unseeded second chain now points into the goal.
            facts.extend((f"link z{size - 9} z0", "link z0 h"))
        task = case("query", "", " ".join(f"{x}:{typ}" for x, typ in obj.items()),
                    ", ".join(facts), goal, length)
        names = [f"o{len(tasks)}_{i}" for i in range(size)]
        rng.shuffle(names)
        tasks.append(_rename(task, dict(zip(obj, names)), rng))
    return model, tasks
