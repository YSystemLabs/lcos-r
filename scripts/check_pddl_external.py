"""Optional interoperability check. Requires the Pyperplan PDDL parser."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.core.pddl_generator import generate_domain, generate_problem, generate_strips_pair
from src.core.reference import Reference
from src.core.search import search
from src.experiment.regression import stage_tasks
from src.experiment.systems import DOMAINS, ExpandOnly, load_deltas, load_sigma_0
from src.rewrite.engine import compile_verified


def follow_up_pairs():
    from src.experiment.p2x_cases import WIDTHS, designs, routing, versions
    for design in designs():
        yield routing(*design)
    for width in WIDTHS:
        for _, model, tasks in versions(width):
            yield model, tasks


def prior_pairs():
    for stage in range(len(DOMAINS)):
        source = ExpandOnly().setup(stage, load_sigma_0(), load_deltas())
        tasks = stage_tasks("single", stage) + stage_tasks("cross", stage)
        for model in (source, compile_verified(source).compiled()):
            yield model, tasks


def parse(model, task, domain, problem):
    from pyperplan.pddl.parser import Parser
    parser = Parser(None)
    parser.dom_input = domain
    parser.prob_input = problem
    parsed = parser.parse_domain(False)
    query = parser.parse_problem(parsed, False)
    if query.name != task["name"] or set(parsed.actions) != set(model.A_t):
        raise ValueError(f"external parse mismatch: {task['name']}")


def check_pair(model, task):
    domain, problem = generate_strips_pair(model, task)
    parse(model, task, domain, problem)
    # Pyperplan is used for parsing only. Exhaust the actual exported pair with
    # the in-repo full BFS and replay any plan against the unmodified source.
    r = search(domain, problem, max_depth=32, nodes_limit=5_000_000)
    if task["expected_status"] == "verified":
        if r.status != "solved" or len(r.plan) != task["expected_length"]:
            raise ValueError((task["name"], r))
        Reference.capture(model, task).interpreter().replay(r.plan)
    elif r.status != "exhausted":
        raise ValueError((task["name"], r))


def main():
    from pyperplan.pddl.tree_visitor import SemanticError
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--p2x", action="store_true")
    args = cli.parse_args()
    total = unsupported = 0
    for model, tasks in (follow_up_pairs() if args.p2x else prior_pairs()):
        domain = generate_domain(model)
        for t in tasks:
            problem = generate_problem(model, t["name"], "lcos-r", t["objects"], t["init"], t["goal"])
            try:
                parse(model, t, domain, problem)
            except SemanticError as exc:
                if not (args.p2x and any(p.negated for p in t["goal"])
                        and "unknown predicate not" in str(exc)):
                    raise
                unsupported += 1
            if args.p2x:
                check_pair(model, t)
            total += 1
    print(f"Direct parse {total - unsupported}/{total}, unsupported negative goals {unsupported}.")
    if args.p2x:
        print(f"Task-specific export {total}/{total} parsed and checked.")


if __name__ == "__main__":
    main()
