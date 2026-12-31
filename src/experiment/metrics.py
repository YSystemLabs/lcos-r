"""Count representation size separately from search work and acceptance."""
from dataclasses import asdict

from src.core.pddl_generator import generate_domain, count_pddl_lines
from src.core.planning import plan_checked


def collect_complexity_metrics(sigma):
    domain = generate_domain(sigma)
    return {**sigma.stats(), "pddl_lines": count_pddl_lines(domain),
            "domain_bytes": len(domain.encode()),
            "model_bytes": len(sigma.to_json(indent=None).encode())}


def collect_planning_metrics(sigma, reference, **budget):
    result = plan_checked(reference, sigma, **budget)
    return {**asdict(result), "name": reference.task()["name"],
            "plan_length": len(result.plan) if result.status == "verified" else None}
