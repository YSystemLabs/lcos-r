#!/usr/bin/env python3
"""Optional interoperability check. Requires the Pyperplan PDDL parser."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.core.pddl_generator import generate_domain, generate_problem
from src.experiment.regression import stage_tasks
from src.experiment.systems import DOMAINS, ExpandOnly, load_deltas, load_sigma_0
from src.rewrite.engine import compile_verified


def main():
    from pyperplan.pddl.parser import Parser
    total = 0
    for stage in range(len(DOMAINS)):
        source = ExpandOnly().setup(stage, load_sigma_0(), load_deltas())
        tasks = stage_tasks("single", stage) + stage_tasks("cross", stage)
        for model in (source, compile_verified(source).compiled()):
            domain = generate_domain(model)
            for t in tasks:
                parser = Parser(None)
                parser.dom_input = domain
                parser.prob_input = generate_problem(model, t["name"], "lcos-r",
                                                     t["objects"], t["init"], t["goal"])
                parsed = parser.parse_domain(False)
                problem = parser.parse_problem(parsed, False)
                if problem.name != t["name"] or set(parsed.actions) != set(model.A_t):
                    raise ValueError(f"external parse mismatch: S{stage} {t['name']}")
                total += 1
    print(f"Parsed {total} domain/problem pairs, counting stages and models separately.")


if __name__ == "__main__":
    main()
