"""Fail-closed checks for the finite LCOS-R IR, before lowering any aliases."""
import re
from src.core import Predicate
from src.core.rules import expand_rules


class ModelError(ValueError):
    pass


def require(condition, reason):
    if not condition:
        raise ModelError(reason)


def identifier(name):
    require(isinstance(name, str) and re.fullmatch("[a-z][a-z0-9_-]*", name)
            and name not in {"not", "and", "or", "define", "forall", "exists"}
            and not name.startswith("absent_"), f"unsafe or reserved identifier: {name}")


def is_a(sigma, actual, expected):
    seen = set()
    while actual in sigma.S_t and actual not in seen:
        if actual == expected:
            return True
        seen.add(actual)
        actual = sigma.S_t[actual]
    return False


def base_name(sig, name):
    if name in sig.views:
        return sig.views[name]["base"]
    return sig.aliases.get(name, name)


def check_atom(sig, p, env):
    if p.name in sig.views:
        types = sig.views[p.name]["param_types"]
    else:
        pred = sig.R_b.get(p.name) or sig.R_g.get(p.name)
        require(pred is not None, f"undeclared predicate: {p.name}")
        types = pred.param_types
    require(isinstance(p.args, list) and all(isinstance(x, str) for x in p.args)
            and type(p.negated) is bool and len(p.args) == len(types),
            f"malformed literal for {p.name}")
    for x, expected in zip(p.args, types):
        require(is_a(sig, env.get(x), expected), f"{p}: {x} has {env.get(x)}, needs {expected}")


def parameters(sig, pairs):
    env = {}
    for n, t in pairs:
        identifier(n)
        require(n not in env and t in sig.S_t, f"duplicate or untyped parameter: {n}/{t}")
        env[n] = t
    return env


def check_signature(sig):
    require("object" in sig.S_t and sig.S_t["object"] is None, "missing root type object")
    for t in sig.S_t:
        identifier(t)
        require(is_a(sig, t, "object"), f"cyclic or missing parent of {t}")
    require(not (sig.R_b.keys() & sig.R_g.keys()), "duplicate boolean/graded predicate")
    require(not (sig.predicate_names() & sig.views.keys()), "view shadows a declaration")
    require(not (sig.aliases.keys() & sig.views.keys()), "alias shadows a view")
    parameters(sig, sig.D_t.items())
    for n, pred in (sig.R_b | sig.R_g).items():
        identifier(n)
        require(n == pred.name and type(pred.arity) is int and pred.arity == len(pred.param_types)
                and all(t in sig.S_t for t in pred.param_types), f"invalid declaration: {n}")
    # The state interpreter assigns special meaning to these relations.
    roles = {"holding": ["agent", "item"], "hand_free": ["agent"],
             "reachable": ["agent", "object"], "on": ["item", "surface"],
             "in": ["item", "storage"]}
    for n, types in roles.items():
        if n in sig.predicate_names() or n in sig.views:
            require(n in sig.R_b and n not in sig.aliases and sig.R_b[n].param_types == types,
                    f"bad state role: {n}")
    for n, p in sig.R_g.items():
        require(type(p.threshold) in (float, int) and 0 <= p.threshold <= 1, f"bad threshold: {n}")
    for n in set(sig.aliases) | set(sig.views):
        identifier(n)
        if n in sig.views:
            require(set(sig.views[n]) == {"base", "param_types"}, f"malformed view: {n}")
            types = sig.views[n]["param_types"]
        else:
            require(n in sig.R_b, f"missing or graded alias: {n}")
            types = sig.R_b[n].param_types
        target = base_name(sig, n)
        require(target in sig.R_b and target not in sig.aliases, f"invalid alias target: {n}")
        base = sig.R_b[target]
        require(len(types) == base.arity and all(is_a(sig, t, u)
                for t, u in zip(types, base.param_types)), f"unsafe alias type: {n}")
    for n, a in sig.A_t.items():
        identifier(n)
        require(n == a.name and a.effects, f"invalid action or missing effects: {n}")
        env = parameters(sig, ((p.name, p.type_name) for p in a.parameters))
        for group in (a.preconditions, a.effects):
            check_literals(sig, group, env)
    for n, c in sig.C_t.items():
        identifier(n)
        require(n == c.name and isinstance(c.actions, list) and c.actions and c.requires,
                f"empty or malformed constraint: {n}")
        for act in c.actions:
            require(act in sig.A_t, f"{n}: unknown action {act}")
            a = sig.A_t[act]
            env = {p.name: p.type_name for p in a.parameters}
            check_literals(sig, a.preconditions + guards(sig, act), env)
    for r in expand_rules(sig.rules):
        require(set(r) == {"name", "params", "op", "body"} and r["body"]
                and r["op"] in ("all", "any"), "malformed query")
        identifier(r["name"])
        env = parameters(sig, r["params"])
        for atom in r["body"]:
            require(set(atom) <= {"name", "args", "negated"}, "unsupported query literal")
            check_atom(sig, Predicate.from_dict(atom), env)


def guards(sig, action):
    return [p for c in sig.C_t.values() if action in c.actions for p in c.requires]


def check_literals(sig, literals, env):
    seen = {}
    for p in literals:
        check_atom(sig, p, env)
        key = (base_name(sig, p.name), tuple(p.args))
        require(key not in seen or seen[key] == p.negated, f"contradiction: {p}")
        seen[key] = p.negated


def check_state(state):
    """The P0 world has unit-capacity hands and a single direct location per item."""
    positions, occupied = {}, set()
    for name, args in state:
        if name == "holding":
            agent, item = args
            require(agent not in occupied, f"hand occupied twice: {agent}")
            occupied.add(agent)
        elif name in ("on", "in"):
            item = args[0]
        else:
            continue
        require(item not in positions, f"multiple locations: {item}")
        positions[item] = (name, args)
    for n, args in state:
        if n == "hand_free":
            require(args[0] not in occupied, "holding with a free hand")
        if n in ("open", "clean", "empty"):
            opposite = {"open": "closed", "clean": "dirty", "empty": "full"}[n]
            require((opposite, args) not in state, f"inconsistent {n}: {args}")


def check_task(sig, task):
    if "name" in task:
        identifier(task["name"])
    objects = parameters(sig, task["objects"].items())
    for key in ("init", "goal"):
        check_literals(sig, task[key], objects)
    facts = {(base_name(sig, p.name), tuple(p.args)) for p in task["init"] if not p.negated}
    check_state(facts)
    # These are derived from initial possession, never an extra resource.
    for name, args in list(facts):
        if name == "holding" and "reachable" in sig.R_b:
            facts.add(("reachable", args))
    if "hand_free" in sig.R_b:
        occupied = {args[0] for n, args in facts if n == "holding"}
        for obj, typ in objects.items():
            if is_a(sig, typ, "agent") and obj not in occupied:
                facts.add(("hand_free", (obj,)))
    for p in task["init"]:
        require(not p.negated or (base_name(sig, p.name), tuple(p.args)) not in facts,
                f"contradictory derived initial fact: {p}")
    return frozenset(facts)
