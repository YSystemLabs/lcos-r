"""Lower only explicit, typed, exact definitions. No synonym guessing."""
from copy import deepcopy

from src.core.validation import check_signature


def apply(sigma):
    check_signature(sigma)
    out = deepcopy(sigma)
    mapping = dict(out.aliases)
    for action in out.A_t.values():
        for p in action.preconditions + action.effects:
            p.name = mapping.get(p.name, p.name)
    for constraint in out.C_t.values():
        for p in constraint.requires:
            p.name = mapping.get(p.name, p.name)
    for rule in out.rules:
        for atom in rule.get("body", ()):
            atom["name"] = mapping.get(atom["name"], atom["name"])
    for name, base in mapping.items():
        decl = out.R_b.pop(name)
        # Retain the narrower public type for initial facts, goals and queries.
        out.views[name] = {"base": base, "param_types": decl.param_types}
    out.aliases.clear()
    check_signature(out)
    return out, {"lowered": {k: deepcopy(out.views[k]) for k in mapping}}
