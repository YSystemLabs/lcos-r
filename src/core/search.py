"""Bounded BFS for the typed, conjunctive PDDL subset emitted by LCOS-R."""
from collections import deque
from dataclasses import dataclass
from itertools import product
import re
from time import perf_counter

from src.core.validation import require


@dataclass(frozen=True)
class Result:
    status: str
    plan: tuple = ()
    bindings: int = 0
    expanded: int = 0
    elapsed_ms: float = 0.0
    reason: str = ""


def _read(text):
    stack = [[]]
    for token in re.findall(r"\(|\)|[^\s()]+", re.sub(r";[^\n]*", "", text.lower())):
        if token == "(":
            stack.append([])
        elif token == ")":
            require(len(stack) > 1, "unexpected close")
            node = stack.pop()
            stack[-1].append(node)
        else:
            stack[-1].append(token)
    require(len(stack) == 1 and len(stack[0]) == 1, "unbalanced or multiple expressions")
    expr = stack[0][0]
    require(expr and expr[0] == "define", "missing define")
    return expr[1:]


def _typed(tokens, variables=False):
    pending, result = [], {}
    it = iter(tokens)
    for token in it:
        if token == "-":
            typ = next(it, None)
            require(pending and typ and typ != "-", "malformed type group")
            for name in pending:
                require(name not in result, f"duplicate name {name}")
                result[name] = typ
            pending = []
        else:
            require(token.startswith("?") == variables, f"bad parameter {token}")
            pending.append(token)
    require(not pending, "explicit types required")
    return result


def _ancestors(types):
    result = {}
    for n in types:
        seen, parent = set(), n
        while parent is not None:
            require(parent in types and parent not in seen, f"bad hierarchy at {parent}")
            seen.add(parent)
            parent = types[parent]
        result[n] = seen
    return result


def _literals(expr, env, types, pred):
    positive, negative = [], []
    require(isinstance(expr, list) and expr, "empty formula")
    for term in (expr[1:] if expr[0] == "and" else [expr]):
        neg = term[0] == "not"
        if neg:
            require(len(term) == 2, "bad negation")
            term = term[1]
        name, *args = term
        require(name in pred and len(pred[name]) == len(args), f"invalid atom {name}")
        for arg, expected in zip(args, pred[name]):
            require(arg in env and expected in types[env[arg]], f"bad argument {arg} for {name}")
        (negative if neg else positive).append((name, tuple(args)))
    require(not set(positive).intersection(negative), "contradictory literals")
    return positive, negative


def parse_domain(text):
    head, requirements, hierarchy, declarations, *blocks = _read(text)
    require(head[0] == "domain" and requirements[0] == ":requirements"
            and set(requirements[1:]) <= {":strips", ":typing", ":negative-preconditions"}
            and hierarchy[0] == ":types" and declarations[0] == ":predicates",
            "unsupported domain structure")
    parents = _typed(hierarchy[1:])
    require("object" not in parents, "object must be the root")
    types = _ancestors({"object": None, **parents})
    predicates, actions = {}, {}
    for name, *params in declarations[1:]:
        values = tuple(_typed(params, True).values())
        require(name not in predicates and all(t in types for t in values), f"bad declaration {name}")
        predicates[name] = values
    for block in blocks:
        require(block[::2] == [":action", ":parameters", ":precondition", ":effect"]
                and len(block) == 8, "unsupported action")
        name, raw, before, after = block[1::2]
        params = _typed(raw, True)
        require(name not in actions and all(t in types for t in params.values()), f"bad action {name}")
        effects = _literals(after, params, types, predicates)
        require(any(effects), "missing effects")
        actions[name] = (params, *_literals(before, params, types, predicates), *effects)
    return head[1], types, predicates, actions


def parse_problem(text, domain, types, predicates):
    head, ref, decl, init, goal = _read(text)
    require(head[0] == "problem" and ref == [":domain", domain] and decl[0] == ":objects"
            and init[0] == ":init" and goal[0] == ":goal" and len(goal) == 2, "invalid problem")
    objects = _typed(decl[1:])
    require(all(t in types for t in objects.values()), "invalid object type")
    facts, _ = _literals(["and", *init[1:]], objects, types, predicates)
    pos, neg = _literals(goal[1], objects, types, predicates)
    return objects, frozenset(facts), frozenset(pos), frozenset(neg)


def ground_actions(actions, choices):
    """Emit the same complete binding records for raw BFS and task selection."""
    for name, (params, *groups) in actions.items():
        for args in product(*(choices[t] for t in params.values())):
            env = dict(zip(params, args))
            grounded = [frozenset((n, tuple(env[x] for x in xs)) for n, xs in group)
                        for group in groups]
            yield (name, args, *grounded)


def search(domain_str, problem_str, timeout_ms=30000, max_depth=8, nodes_limit=50000):
    """Count expanded states and tested bindings separately. Only exhaustion proves failure."""
    start = perf_counter()
    try:
        domain, types, predicates, actions = parse_domain(domain_str)
        objects, initial, goal, forbidden = parse_problem(problem_str, domain, types, predicates)
        require(min(max_depth, nodes_limit, timeout_ms) >= 0, "negative budget")
    except (ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        return Result("invalid", elapsed_ms=1000 * (perf_counter() - start), reason=str(exc))
    choices = {t: [x for x, u in objects.items() if t in types[u]] for t in types}
    return search_grounded(initial, goal, forbidden, ground_actions(actions, choices),
                           start=start, deadline=start + timeout_ms / 1000,
                           max_depth=max_depth, nodes_limit=nodes_limit)


def search_grounded(initial, goal, forbidden, moves, *, start, deadline, max_depth, nodes_limit):
    """Unit-cost search. Accept a lazy iterator or an immutable task-local tuple."""
    bindings = expanded = 0

    def finish(status, plan=(), reason=""):
        return Result(status, plan, bindings, expanded, 1000 * (perf_counter() - start), reason)

    def done(state):
        return goal <= state and forbidden.isdisjoint(state)

    if perf_counter() >= deadline:
        return finish("timeout")
    if done(initial):
        return finish("solved")
    queue, seen, cutoff = deque([(initial, ())]), {initial}, False
    # Materialize at most the first state's budget, once. No unbounded pre-grounding.
    # Prepared sessions already supply a reusable tuple.
    cache = moves if isinstance(moves, tuple) else []
    while queue:
        if perf_counter() >= deadline:
            return finish("timeout")
        state, plan = queue.popleft()
        if len(plan) == max_depth:
            cutoff = True
            continue
        expanded += 1
        for move in (moves if expanded == 1 else cache):
            if perf_counter() >= deadline:
                return finish("timeout")
            if bindings >= nodes_limit:
                return finish("binding_limit")
            bindings += 1
            if expanded == 1 and cache is not moves:
                cache.append(move)
            name, args, pre, neg, add, delete = move
            if not pre <= state or not neg.isdisjoint(state):
                continue
            nxt = (state - delete) | add
            if nxt in seen:
                continue
            path = plan + (f"{name}({', '.join(args)})",)
            if done(nxt):
                return finish("solved", path)
            seen.add(nxt)
            queue.append((nxt, path))
    return finish("depth_limit" if cutoff else "exhausted")


def solve_bfs(domain_str, problem_str, timeout_ms=30000, max_depth=8, nodes_limit=50000):
    """Legacy raw-search tuple. Use plan_checked for any claim about a validated plan."""
    r = search(domain_str, problem_str, timeout_ms, max_depth, nodes_limit)
    return list(r.plan), r.elapsed_ms, r.status == "solved", r.bindings
