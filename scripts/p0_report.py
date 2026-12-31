#!/usr/bin/env python3
"""Create reproducible P0 evidence. Keep timing and restorable snapshots in results/v2/."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src.experiment.regression import run


def evidence(rows):
    comparisons = []
    for row in rows:
        comparisons.append({
            "stage": row["stage"], "system": row["system"], "budget": row["budget"],
            "outcomes": row["counts"],
            "active": row["size"]["total_complexity"],
            "views": row["size"]["public_views"],
            "query_heads": row["size"]["query_heads"],
            "query_bodies": row["size"]["rules"],
            "model_bytes": row["size"]["model_bytes"],
            "domain_bytes": row["size"]["domain_bytes"],
            "bindings": sum(x["bindings"] for x in row["cases"]),
            "expanded": sum(x["expanded"] for x in row["cases"]),
        })
    # Each S4 case is stored once after checking both systems and both budgets.
    final = [r for r in rows if r["stage"] == 4]
    cases = []
    for row in final:
        observations = [{k: v for k, v in case.items() if k not in ("elapsed_ms", "reason")}
                        for case in row["cases"]]
        if cases and observations != cases:
            raise RuntimeError("S4 outputs diverged. Report the models separately.")
        cases = observations
    return dict(comparisons=comparisons, shared_s4_cases=cases)


def main():
    data = {phase: evidence(run(phase)) for phase in ("single", "cross")}
    out = ROOT / "results" / "p0-regression.json"
    out.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
