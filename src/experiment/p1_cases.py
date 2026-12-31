"""Fixed evaluation inputs. No planner, selector or rewrite is imported here."""
from itertools import permutations

from src.core import Predicate
from src.experiment.systems import DOMAINS, generate_cross_domain_tasks, generate_domain_tasks

DELTAS = tuple(DOMAINS[1:])
ORDERS = tuple(permutations(DELTAS))
ROTATIONS = tuple(DELTAS[i:] + DELTAS[:i] for i in range(len(DELTAS)))
SIZES = (0, 2, 4, 8, 12, 16, 24)


def atoms(text):
    result = []
    for term in text.split(","):
        if term.strip():
            name, *args = term.split()
            result.append(Predicate(name.lstrip("!"), args, name.startswith("!")))
    return result


def case(name, domains, objects, start, goal, steps):
    """The expected minimum is specified by hand. None denotes a negative."""
    task = dict(name=name, involved_domains=domains.split(),
                objects=dict(token.split(":") for token in objects.split()),
                init=atoms(start), goal=atoms(goal),
                expected_status="unsolvable" if steps is None else "verified")
    if steps is not None:
        task["expected_length"] = steps
    return task


def heldout():
    """Five new, hand-authored families of four cases each, frozen before tuning."""
    cases = []
    for family, domain, obj, tool, location, package, done, processed, veto in [
        ("checkout", "retail", "fruit", "barcode_scanner", "shelf", "plastic_bag",
         "bagged", "scanned", "hot"),
        ("archive", "office", "document", "stamp", "desk", "felt_bag",
         "filed", "stamped", "confidential"),
    ]:
        body = f"r:agent x:{obj} s:{location} b:{package}"
        equipped = body + f" t:{tool}"
        start = "on x s, reachable r x, graspable x"
        with_tool = start + ", holding r t"
        goal = f"{done} x, in x b, !on x s, hand_free r"
        cases.extend([
            case(family + "_chain", domain, equipped, with_tool, goal, 4),
            case(family + "_ready", domain, body, start + f", {processed} x", goal, 2),
            case(family + "_missing_tool", domain, body, start, goal, None),
            case(family + "_veto", domain, equipped, with_tool + f", {veto} x", goal, None),
        ])

    team = "a:agent b:agent x:cup y:bowl"
    cases.extend([
        case("relay_transfer", "", team, "holding a x", "holding b x, hand_free a, !holding a x", 1),
        case("relay_occupied", "", team, "holding a x, holding b y",
             "holding b x, hand_free a, !holding b y", 2),
        case("relay_capacity", "", team, "holding a x, holding b y",
             "holding b x, holding b y", None),
        case("relay_already", "", team, "holding b x", "holding b x, hand_free a", 0),
    ])
    doors = "r:agent x:drawer y:fridge"
    initial = "open x, closed y, reachable r x"
    cases.extend([
        case("signed_pair", "", doors, initial + ", reachable r y", "!open x, !closed y", 2),
        case("signed_missing", "", doors, initial, "!open x, !closed y", None),
        case("signed_lock", "office", "r:agent k:key d:door_lock",
             "holding r k, locked d", "!locked d, hand_free r", 2),
        case("signed_wipe", "", "r:agent s:counter t:sponge",
             "holding r t, dirty s", "!dirty s, clean s, hand_free r", 2),
    ])
    kitchen = "r:agent t:tray x:salad s:conveyor_belt k:knife"
    start = "holding r k, on_belt x s, reachable r x, graspable x"
    goal = "sliced x, served x, on_tray x t, !on_belt x s, hand_free r"
    domains = "industrial restaurant retail"
    cases.extend([
        case("kitchen_prepare", domains, kitchen, start + ", cooked x", goal, 5),
        case("kitchen_portioned", domains, kitchen, start + ", cooked x, sliced x", goal, 4),
        case("kitchen_load", domains, kitchen, start + ", cooked x, shelf_load t", goal, None),
        case("kitchen_uncooked", domains, kitchen, start, goal, None),
    ])
    return cases


def corpus():
    tasks = []
    for d in DOMAINS:
        for task in generate_domain_tasks(d):
            tasks.append({**task, "involved_domains": [d]})
    tasks.extend(generate_cross_domain_tasks())
    return [dict(t, split="p0") for t in tasks] + [dict(t, split="new") for t in heldout()]


def active(tasks, order, stage):
    available = {"domestic", *order[:stage]}
    return [t for t in tasks if set(t["involved_domains"]) <= available]


def stress():
    """Separate extrapolation split. Counts are distractors, not repetitions."""
    for n in SIZES:
        unrelated = heldout()[0]
        parallel = case("parallel", "", "r:agent x:oven y:microwave z:kettle",
                        "reachable r x, reachable r y, reachable r z",
                        "powered_on x, powered_on y, powered_on z", 3)
        coupled = case("coupled", "", "r:agent x:shirt h:hook s:table",
                       "on x s, reachable r x, graspable x",
                       "folded x, hung x, hand_free r", 3)
        for i in range(n):
            key = f"d{i:02}"
            for t in (unrelated, parallel):
                t["objects"][key] = "oven"
                t["init"].extend(atoms(f"reachable r {key}"))
            coupled["objects"][key] = "shirt"
            coupled["init"].extend(atoms(f"on {key} s, reachable r {key}, graspable {key}"))
        for family, t in (("unrelated", unrelated), ("parallel", parallel), ("coupled", coupled)):
            yield {**t, "name": f"{family}_{n}", "family": family, "n": n, "split": "stress"}
