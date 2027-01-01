"""Independent interpreter of the frozen, uncompiled model.

No PDDL, search, rewrite or planner transition code is used here. The shared
schema checker only rejects malformed inputs. The default absence check is
a bounded DFS over source actions. See local_proof for the opt-in P2 check.
"""
from collections import defaultdict
from dataclasses import dataclass
from itertools import product
import json
import re

from src.core import Predicate, SemanticSignature
from src.core.validation import check_signature, check_task


@dataclass(frozen=True)
class Reference:
    model: str
    problem: str

    @classmethod
    def capture(cls, sigma, task):
        check_signature(sigma)
        check_task(sigma, task)
        raw = {"name": task["name"], "objects": task["objects"]}
        for key in ("init", "goal"):
            raw[key] = [p.to_dict() for p in task[key]]
        return cls(sigma.to_json(indent=None), json.dumps(raw, sort_keys=True))

    def task(self):
        obj = json.loads(self.problem)
        for key in ("init", "goal"):
            obj[key] = [Predicate.from_dict(x) for x in obj[key]]
        return obj

    def interpreter(self):
        return Interpreter(SemanticSignature.from_dict(json.loads(self.model)), self.task())


class ReplayError(ValueError):
    pass


class Interpreter:
    def __init__(self, sig, task, *, guard_index=None):
        self.sig = sig
        self.task = task
        self._guard_index = guard_index
        # Prepared versions allocate sets only for inhabited types. Empty domains
        # still supply no candidates during the independent, full-source DFS.
        self.domains = defaultdict(set) if guard_index is not None else {n: set() for n in sig.S_t}
        for x, typ in task["objects"].items():
            while typ is not None:
                self.domains[typ].add(x)
                typ = sig.S_t[typ]
        self.definitions = dict(sig.aliases)
        for name, view in sig.views.items():
            self.definitions[name] = view["base"]
        state = {self._fact(p, {}) for p in task["init"] if not p.negated}
        held = {args for name, args in state if name == "holding"}
        if "reachable" in sig.R_b:
            state.update(("reachable", pair) for pair in held)
        if "hand_free" in sig.R_b:
            for agent in self.domains.get("agent", set()):
                if not any(agent == a for a, _ in held):
                    state.add(("hand_free", (agent,)))
        self.initial = frozenset(state)
        self._invariants(self.initial)

    def _fact(self, p, assignment):
        return self.definitions.get(p.name, p.name), tuple(assignment.get(x, x) for x in p.args)

    def _holds(self, state, p, assignment):
        return (self._fact(p, assignment) in state) != p.negated

    def goal(self, state):
        return all(self._holds(state, p, {}) for p in self.task["goal"])

    def _invariants(self, state):
        held_by, located = {}, set()
        for name, args in state:
            if name in ("holding", "in", "on"):
                item = args[1] if name == "holding" else args[0]
                if item in located:
                    raise ReplayError(f"conflicting direct locations for {item}")
                located.add(item)
            if name == "holding":
                agent, obj = args
                if agent in held_by:
                    raise ReplayError(f"hand capacity exceeded for {agent}")
                held_by[agent] = obj
                if "reachable" in self.sig.R_b and ("reachable", args) not in state:
                    raise ReplayError("held item is unreachable")
            if name == "open" and ("closed", args) in state:
                raise ReplayError("simultaneously open and closed")
            if name == "empty" and ("full", args) in state:
                raise ReplayError("simultaneously empty and full")
            if name == "clean" and ("dirty", args) in state:
                raise ReplayError("simultaneously dirty and clean")
        if "hand_free" in self.sig.R_b:
            for agent in self.domains.get("agent", set()):
                if (("hand_free", (agent,)) in state) == (agent in held_by):
                    raise ReplayError("inconsistent hand availability")

    def _advance(self, state, a, env):
        if not all(self._holds(state, p, env) for p in a.preconditions):
            return None
        constraints = (self.sig.C_t.values() if self._guard_index is None
                       else self._guard_index.get(a.name, ()))
        for c in constraints:
            if a.name in c.actions and not all(self._holds(state, p, env) for p in c.requires):
                return None
        nxt = set(state)
        for effect in a.effects:
            if effect.negated:
                nxt.discard(self._fact(effect, env))
        for effect in a.effects:
            if not effect.negated:
                nxt.add(self._fact(effect, env))
        self._invariants(nxt)
        return frozenset(nxt)

    def _decode(self, index, text):
        match = re.fullmatch(r"([a-z][a-z0-9_-]*)\(([^()]*)\)", text)
        if not match or match[1] not in self.sig.A_t:
            raise ReplayError(f"step {index}: unknown action {text}")
        action = self.sig.A_t[match[1]]
        args = [x.strip() for x in match[2].split(",")] if match[2] else []
        if len(args) != len(action.parameters):
            raise ReplayError(f"step {index}: bad arity")
        env = {}
        for p, x in zip(action.parameters, args):
            if x not in self.domains[p.type_name]:
                raise ReplayError(f"step {index}: {x} must have type {p.type_name}")
            env[p.name] = x
        return action, env

    def replay(self, plan, require_goal=True):
        state = self.initial
        for index, text in enumerate(plan, 1):
            action, env = self._decode(index, text)
            state = self._advance(state, action, env)
            if state is None:
                raise ReplayError(f"step {index}: precondition or guard failed for {text}")
        if require_goal and not self.goal(state):
            raise ReplayError("original goal not met")
        return state

    def reachability(self, max_checks=200000):
        """Return reachable / unreachable / unknown. Never infer absence from a cap."""
        initial = frozenset(self.initial)
        stack, visited = [initial], {initial}
        self.reachability_checks = 0
        while stack:
            state = stack.pop()
            if self.goal(state):
                return "reachable"
            for a in self.sig.A_t.values():
                domains = [sorted(self.domains[p.type_name]) for p in a.parameters]
                for args in product(*domains):
                    if self.reachability_checks >= max_checks:
                        return "unknown"
                    self.reachability_checks += 1
                    env = dict(zip((p.name for p in a.parameters), args))
                    nxt = self._advance(state, a, env)
                    if nxt is not None and nxt not in visited:
                        if self.goal(nxt):
                            return "reachable"
                        visited.add(nxt)
                        stack.append(nxt)
        return "unreachable"
