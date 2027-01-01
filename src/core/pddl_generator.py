"""Export the checked IR to typed STRIPS. Negative guards use complementary facts."""
from itertools import product

from src.core import Predicate
from src.core.validation import (base_name, check_signature, check_task, guards,
                                 identifier, is_a)
from src.core.search import parse_domain, solve_bfs  # compatibility exports


def _negative_guards(sig):
    return {base_name(sig, p.name) for name, act in sig.A_t.items()
            for p in act.preconditions + guards(sig, name) if p.negated}


def _predicates(sig):
    return {n: p for n, p in (sig.R_b | sig.R_g).items() if n not in sig.aliases}


def _atom(name, args):
    return "(" + " ".join([name, *args]) + ")"


def _and(terms):
    return _atom("and", list(dict.fromkeys(terms)))


def generate_domain(sigma, domain_name="lcos-r"):
    identifier(domain_name)
    check_signature(sigma)
    return _domain_text(sigma, domain_name, _negative_guards(sigma))


def _domain_text(sigma, domain_name, negatives):
    lines = [f"(define (domain {domain_name})", "  (:requirements :strips :typing :negative-preconditions)", "  (:types"]
    for t, parent in sorted(sigma.S_t.items()):
        if parent is not None:
            lines.append(f"    {t} - {parent}")
    lines += ["  )", "  (:predicates"]
    for n, p in sorted(_predicates(sigma).items()):
        args = [f"?p{i} - {tp}" for i, tp in enumerate(p.param_types)]
        lines.append("    " + _atom(n, args))
        if n in negatives:
            lines.append("    " + _atom("absent_" + n, args))
    lines.append("  )")
    for name, action in sorted(sigma.A_t.items()):
        params = " ".join(f"?{p.name} - {p.type_name}" for p in action.parameters)
        pre, effects = [], []
        for p in action.preconditions + guards(sigma, name):
            pred = base_name(sigma, p.name)
            pre.append(_atom(("absent_" if p.negated else "") + pred, ["?" + x for x in p.args]))
        for p in action.effects:
            pred = base_name(sigma, p.name)
            args = ["?" + x for x in p.args]
            term = _atom(pred, args)
            effects.append(f"(not {term})" if p.negated else term)
            if pred in negatives:
                other = _atom("absent_" + pred, args)
                effects.append(other if p.negated else f"(not {other})")
        lines.extend([f"  (:action {name}", f"    :parameters ({params})",
                      f"    :precondition {_and(pre)}", f"    :effect {_and(effects)}", "  )"])
    return "\n".join(lines + [")"])


def generate_problem(sigma, problem_name, domain_name, objects, init_facts, goal_facts):
    identifier(problem_name)
    identifier(domain_name)
    check_signature(sigma)
    facts = set(check_task(sigma, dict(objects=objects, init=init_facts, goal=goal_facts)))
    return _problem_text(sigma, problem_name, domain_name, objects, facts, goal_facts,
                         _complements(sigma))


def generate_strips_pair(sigma, task, domain_name="lcos-r"):
    """Task-specific export for parsers accepting only positive goal literals.

    Keep the domain and problem together. Complements needed by this task may
    differ from those in the planner's reusable domain.
    """
    identifier(domain_name)
    check_signature(sigma)
    identifier(task["name"])
    facts = set(check_task(sigma, task))
    negatives = _negative_guards(sigma)
    goals = []
    for p in task["goal"]:
        if p.negated:
            name = base_name(sigma, p.name)
            negatives.add(name)
            goals.append(Predicate("absent_" + name, list(p.args)))
        else:
            goals.append(p)
    predicates = _predicates(sigma)
    complements = [(n, tuple(predicates[n].param_types)) for n in sorted(negatives)]
    domain = _domain_text(sigma, domain_name, negatives)
    problem = _problem_text(sigma, task["name"], domain_name, task["objects"], facts,
                            goals, complements)
    return domain, problem


def _complements(sigma):
    """Static metadata only. Values of all facts are task-local."""
    predicates = _predicates(sigma)
    return tuple((n, tuple(predicates[n].param_types)) for n in sorted(_negative_guards(sigma)))


def _problem_text(sigma, problem_name, domain_name, objects, facts, goal_facts, complements):
    """Internal renderer after signature and task validation."""
    for n, param_types in complements:
        domains = [[x for x, typ in objects.items() if is_a(sigma, typ, t)]
                   for t in param_types]
        for args in product(*domains):
            if (n, args) not in facts:
                facts.add(("absent_" + n, args))
    lines = [f"(define (problem {problem_name})", f"  (:domain {domain_name})", "  (:objects"]
    lines.extend(f"    {x} - {t}" for x, t in sorted(objects.items()))
    lines += ["  )", "  (:init"]
    lines.extend("    " + _atom(n, args) for n, args in sorted(facts))
    goal = []
    for p in goal_facts:
        term = _atom(base_name(sigma, p.name), p.args)
        goal.append(f"(not {term})" if p.negated else term)
    return "\n".join(lines + ["  )", f"  (:goal {_and(goal)})", ")"])


def count_pddl_lines(pddl_str):
    return sum(bool(s.strip()) for s in pddl_str.splitlines())
