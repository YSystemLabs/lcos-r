"""P1.5 workloads, fixed separately from the experimental planner."""
from src.core import ActionTemplate, BoolPredicate, Constraint, Predicate, TypedParam
from src.experiment.p1_cases import atoms, case

SIZES = (0, 3, 7, 11)
GROWTH = (0, 12, 48, 144, 360)
FAMILIES = ("drawers", "unlock", "print_batch", "wipe_batch",
            "one_dish", "brooms", "boxes", "no_key")


def heldout():
    """Eight families, four sizes. Counts are alternative objects, not resamples."""
    for n in SIZES:
        for family in FAMILIES:
            objects = {"r": "agent"}
            init, goals = [], []
            steps = None
            if family == "drawers":
                for i in range(n + 4):
                    x = f"drawer{i}"
                    objects[x] = "drawer"
                    init.extend([f"closed {x}", f"reachable r {x}"])
                    if i < 4:
                        goals.append(f"open {x}")
                steps = 4
            if family in ("unlock", "no_key"):
                if family == "unlock":
                    objects["key"] = "key"
                    init.append("holding r key")
                    steps = 5
                for i in range(n + 4):
                    x = f"lock{i}"
                    objects[x] = "door_lock"
                    init.append(f"locked {x}")
                    if i < 4:
                        goals.append(f"!locked {x}")
                goals.append("hand_free r")
            if family == "print_batch":
                objects.update(p="printer", s="shredder")
                init.extend(["reachable r p", "powered_on p", "reachable r s", "powered_on s"])
                for i in range(n + 4):
                    x = f"form{i}"
                    objects[x] = "reimbursement_form"
                    if i < 3:
                        goals.append(f"printed {x}")
                    elif i == 3:
                        goals.append(f"shredded {x}")
                steps = 4
            if family == "wipe_batch":
                objects["tool"] = "sponge"
                init.append("holding r tool")
                for i in range(n + 3):
                    x = f"table{i}"
                    objects[x] = "table"
                    init.append(f"dirty {x}")
                    if i < 3:
                        goals.extend([f"clean {x}", f"!dirty {x}"])
                steps = 3
            if family == "one_dish":
                objects["t"] = "tray"
                for i in range(n + 1):
                    x = f"meal{i}"
                    objects[x] = "salad"
                    init.extend([f"on_tray {x} t", f"cooked {x}"])
                goals.append("served meal0")
                steps = 1
            if family == "brooms":
                objects["s"] = "surface"
                init.append("dirty s")
                for i in range(n + 1):
                    x = f"tool{i}"
                    objects[x] = "broom"
                    init.extend([f"on {x} s", f"reachable r {x}", f"graspable {x}"])
                goals.append("clean s")
                steps = 2
            if family == "boxes":
                objects["x"] = "memory_module"
                init.append("holding r x")
                for i in range(n + 1):
                    objects[f"box{i}"] = "target_box"
                goals.extend(["packed x", "hand_free r"])
                steps = 1
            spec = " ".join(f"{k}:{v}" for k, v in objects.items())
            yield dict(case(f"eval_{family}_{n}", "", spec, ", ".join(init),
                            ", ".join(goals), steps), family=family, n=n)


def grow(base, count, linked):
    """Both conditions have the same typed vocabulary, guards, queries and arities.

    The only difference is the second effect of each new action. In the linked
    setting that effect can also satisfy a protected goal or precondition.
    """
    from copy import deepcopy
    s = deepcopy(base)
    for i in range(count):
        act, log, flag = f"inspect_{i}", f"logged_{i}", f"marked_{i}"
        s.S_t[f"device_{i}"] = "appliance"
        for name in (log, flag):
            s.R_b[name] = BoolPredicate(name, 1, ["appliance"])
        s.A_t[act] = ActionTemplate(act, [TypedParam("x", "appliance"), TypedParam("a", "agent")],
                                    [], atoms(f"{log} x, {'powered_on' if linked else flag} x"))
        guard = f"permit_{i}"
        s.C_t[guard] = Constraint(guard, [act], [Predicate("reachable", ["a", "x"])])
        s.rules.append(dict(name=f"audit_{i}", params=[["x", "appliance"]], op="all",
                            body=[p.to_dict() for p in atoms(f"{log} x, {flag} x")]))
    return s


def fixed():
    return [
        case("power", "", "r:agent a:oven", "reachable r a", "powered_on a", 1),
        case("two", "", "r:agent a:oven b:kettle", "reachable r a, reachable r b",
             "powered_on a, powered_on b", 2),
        case("print", "", "r:agent p:printer f:document", "reachable r p", "printed f", 2),
        case("shred", "", "r:agent s:shredder f:document", "reachable r s", "shredded f", 2),
        case("unreachable", "", "r:agent a:oven", "", "powered_on a", None),
    ]
