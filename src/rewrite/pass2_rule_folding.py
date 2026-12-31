"""Share alpha-identical bodies while preserving every typed public query."""
from copy import deepcopy

from src.core.rules import expand_rules
from src.core.validation import check_signature, require


def _body_key(r):
    positions = {v: i for i, (v, _) in enumerate(r["params"])}
    literals = tuple((p["name"], p.get("negated", False),
                      tuple(positions[x] for x in p.get("args", ()))) for p in r["body"])
    return tuple(t for _, t in r["params"]), r["op"], literals


def apply(sigma):
    check_signature(sigma)
    out = deepcopy(sigma)
    full = expand_rules(out.rules)
    bodies, shared, out.rules = {}, {}, []
    for r in full:
        key = _body_key(r)
        if key in bodies:
            shared[r["name"]] = bodies[key]
            out.rules.append(dict(name=r["name"], params=r["params"], ref=bodies[key]))
        else:
            bodies[key] = r["name"]
            out.rules.append(r)
    check_signature(out)
    require(expand_rules(out.rules) == full, "query expansion did not round-trip")
    return out, {"shared": shared, "heads": len(full), "bodies": len(bodies)}
