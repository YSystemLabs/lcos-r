"""Deterministic paired regression fixtures. No pseudo-replicates or hypothesis tests."""
from collections import Counter
from dataclasses import asdict
import json
from pathlib import Path

from src.core.reference import Reference
from src.core.test_suite import run_q_star
from src.experiment.metrics import collect_complexity_metrics, collect_planning_metrics
from src.experiment.systems import (
    DOMAINS, ExpandOnly, generate_cross_domain_tasks, generate_domain_tasks,
    load_deltas, load_sigma_0,
)
from src.rewrite.engine import compile_verified


RESULTS = Path(__file__).resolve().parents[2] / "results" / "v2"
BUDGETS = {"standard": dict(max_depth=8, nodes_limit=50000),
           "relaxed": dict(max_depth=12, nodes_limit=200000)}


def stage_tasks(phase, stage):
    if phase == "single":
        return [t for d in DOMAINS[:stage + 1] for t in generate_domain_tasks(d)]
    if phase == "cross":
        return [t for t in generate_cross_domain_tasks()
                if set(t["involved_domains"]) <= set(DOMAINS[:stage + 1])]
    raise ValueError(f"unknown phase {phase}")


def evaluate(stage, phase, tasks, budgets):
    source = ExpandOnly().setup(stage, load_sigma_0(), load_deltas())
    refs = [Reference.capture(source, t) for t in tasks]
    artifact = compile_verified(source, tasks, f"v2-{phase}-s{stage}")
    compiled = artifact.compiled()
    audit = artifact.log()
    if any(r.get("rollback") for r in audit):
        raise RuntimeError(f"rejected rewrite at S{stage}: {artifact.log()}")
    out = RESULTS / phase
    out.mkdir(exist_ok=True, parents=True)
    # A model pair and a copy of the task set allow exact restoration and revalidation.
    (out / f"s{stage}.json").write_text(json.dumps(asdict(artifact), indent=2), encoding="utf-8")
    rows = []
    for name, model in (("Expand-Only", source), ("Expand+Rewrite", compiled)):
        suite = run_q_star(model)
        if suite.failed:
            raise RuntimeError(suite.to_dict())
        for label, budget in budgets.items():
            samples = [collect_planning_metrics(model, ref, **budget) for ref in refs]
            for case, task in zip(samples, tasks):
                expected = task.get("expected_status", "verified")
                before = audit[-1]["source_observations"][case["name"]]
                if (case["status"] != expected or
                        [case["status"], case["plan_length"]] != before):
                    raise RuntimeError(f"{phase} S{stage} {name} {label}: {case}")
            rows.append(dict(stage=stage, system=name, budget=label, limits=budget,
                             counts=dict(Counter(x["status"] for x in samples)),
                             size=collect_complexity_metrics(model), cases=samples))
    return rows


def report(rows):
    for row in rows:
        size = row["size"]
        print(f"S{row['stage']} {row['system']:15s} {row['budget']:8s} "
              f"active={size['total_complexity']} views={size['public_views']} "
              f"heads={size['query_heads']} {row['counts']}")


def run(phase):
    budgets = BUDGETS if phase == "cross" else {"standard": BUDGETS["standard"]}
    rows = []
    for stage in range(len(DOMAINS)):
        tasks = stage_tasks(phase, stage)
        if tasks:
            rows.extend(evaluate(stage, phase, tasks, budgets))
    (RESULTS / phase / "results.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    report(rows)
    return rows


def summarize(phase):
    rows = json.loads((RESULTS / phase / "results.json").read_text(encoding="utf-8"))
    report(rows)
