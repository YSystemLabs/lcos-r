#!/usr/bin/env python3
"""Export v2 examples and independently replay all ten domestic plans."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.core.pddl_generator import generate_domain, generate_problem
from src.core.reference import Reference
from src.experiment.metrics import collect_planning_metrics
from src.experiment.regression import RESULTS
from src.experiment.systems import generate_domain_tasks, load_sigma_0


def main():
    out = RESULTS / "pddl"
    out.mkdir(exist_ok=True, parents=True)
    sig = load_sigma_0()
    (out / "domestic_domain.pddl").write_text(generate_domain(sig), encoding="utf-8")
    rows = []
    for t in generate_domain_tasks("domestic"):
        problem = generate_problem(sig, t["name"], "lcos-r", t["objects"], t["init"], t["goal"])
        (out / (t["name"] + "_problem.pddl")).write_text(problem, encoding="utf-8")
        row = collect_planning_metrics(sig, Reference.capture(sig, t))
        if row["status"] != "verified":
            raise RuntimeError(row)
        rows.append(row)
    (out / "results.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    print(f"{len(rows)} verified plans in {out}")


if __name__ == "__main__":
    main()
