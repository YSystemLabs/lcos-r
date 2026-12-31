"""Typed, non-recursive queries. A shared body never replaces a public head."""
from copy import deepcopy

from src.core import Predicate


def expand_rules(rules):
    """Restore original heads, variable names and literal order. No chains."""
    definitions = {}
    expanded = []
    for record in rules:
        r = deepcopy(record)
        name = r["name"]
        if name in definitions:
            raise ValueError(f"duplicate rule {name}")
        if "ref" in r:
            if set(r) != {"name", "params", "ref"}:
                raise ValueError("invalid shared body")
            source = definitions.get(r.pop("ref"))
            if not source or "ref" in source:
                raise ValueError(f"invalid or recursive reference for {name}")
            if [t for _, t in r["params"]] != [t for _, t in source["params"]]:
                raise ValueError(f"rule parameter mismatch for {name}")
            rename = {old: new for (old, _), (new, _) in zip(source["params"], r["params"])}
            r["op"] = source["op"]
            r["body"] = deepcopy(source["body"])
            for atom in r["body"]:
                if "args" in atom:
                    atom["args"] = [rename[v] for v in atom["args"]]
        definitions[name] = record
        expanded.append(r)
    return expanded


def evaluate_rule(sigma, name, args, objects, facts):
    """Evaluate one ground query over signed input facts under closed-world semantics."""
    from src.core.validation import check_atom, check_signature, is_a, base_name

    check_signature(sigma)
    rule = next((r for r in expand_rules(sigma.rules) if r["name"] == name), None)
    if rule is None or len(args) != len(rule["params"]):
        raise ValueError(f"unknown query or wrong arity: {name}")
    env = {}
    for (v, want), obj in zip(rule["params"], args):
        if not is_a(sigma, objects.get(obj), want):
            raise ValueError(f"bad query argument: {obj}")
        env[v] = obj
    state = {}
    for fact in facts:
        check_atom(sigma, fact, objects)
        key = (base_name(sigma, fact.name), tuple(fact.args))
        if key in state and state[key] == fact.negated:
            raise ValueError("inconsistent query input")
        state[key] = not fact.negated
    truth = []
    for atom in rule["body"]:
        p = Predicate.from_dict(atom)
        key = (base_name(sigma, p.name), tuple(env[x] for x in p.args))
        truth.append(state.get(key, False) != p.negated)
    return (all if rule["op"] == "all" else any)(truth)
