"""Versioned, reversible compilation of the finite LCOS-R model."""
from copy import deepcopy
from dataclasses import dataclass
import json
from time import perf_counter

from src.core import SemanticSignature
from src.core.planning import plan_checked
from src.core.reference import Reference
from src.core.rules import expand_rules
from src.core.validation import check_signature, require
from src.rewrite import pass1_predicate_elimination, pass2_rule_folding, pass3_object_pruning


def contract(sig):
    """Compare the public vocabulary, full rules and transition templates.

    Only an explicitly defined view and an expanded body are normalized.
    This checker operates on serialized records, independently of the passes.
    """
    check_signature(sig)
    data = json.loads(sig.to_json())
    for name, base in data.pop("aliases").items():
        types = data["R_b"].pop(name)["param_types"]
        data["views"][name] = {"base": base, "param_types": types}
    data["rules"] = expand_rules(data["rules"])
    groups = [a[k] for a in data["A_t"].values() for k in ("preconditions", "effects")]
    groups.extend(c["requires"] for c in data["C_t"].values())
    groups.extend(r["body"] for r in data["rules"])
    for group in groups:
        for atom in group:
            if atom["name"] in data["views"]:
                atom["name"] = data["views"][atom["name"]]["base"]
    return data


@dataclass(frozen=True)
class RewriteArtifact:
    source_json: str
    compiled_json: str
    audit_json: str
    problems: tuple

    def __post_init__(self):
        # JSON deserializers return lists. Keep the frozen problem set immutable.
        object.__setattr__(self, "problems", tuple(self.problems))

    def restore(self):
        return SemanticSignature.from_dict(json.loads(self.source_json))

    def compiled(self):
        return SemanticSignature.from_dict(json.loads(self.compiled_json))

    def log(self):
        return json.loads(self.audit_json)

    def revalidate(self, extra_tasks, *, test_version):
        """Rebuild from source, retaining every old problem when Q grows."""
        prior = [Reference(self.source_json, data).task() for data in self.problems]
        observations = self.log()[-1]["source_observations"]
        for task in prior:
            status, length = observations[task["name"]]
            task["expected_status"] = status
            if length is not None:
                task["expected_length"] = length
        return compile_verified(self.restore(), prior + list(extra_tasks), test_version)


def _observe(ref, model, expected):
    result = plan_checked(ref, model)
    allowed = {"verified", "unsolvable"} if expected is None else {expected}
    require(result.status in allowed and result.status in {"verified", "unsolvable"},
            f"{ref.task()['name']}: {result.status} {result.reason}")
    return result.status, len(result.plan) if result.status == "verified" else None


def compile_verified(sigma, tasks=(), test_version="p0-v2"):
    """Freeze the original model and Q. Reject changes to the contract or observations."""
    start = perf_counter()
    original = contract(sigma)
    source = sigma.to_json(indent=None)
    tasks = list(tasks)
    refs = [Reference.capture(sigma, task) for task in tasks]
    names = [r.task()["name"] for r in refs]
    require(len(set(names)) == len(names), "duplicate task identifiers")
    observations = [_observe(r, sigma, t.get("expected_status")) for r, t in zip(refs, tasks)]
    for task, (status, length) in zip(tasks, observations):
        if "expected_length" in task:
            require(status == "verified" and task["expected_length"] == length,
                    f"{task['name']}: unexpected source plan length {length}")
    current = deepcopy(sigma)
    log = []
    for i, module in enumerate((pass1_predicate_elimination, pass2_rule_folding), 1):
        record = dict(test_version=test_version, tasks=len(refs), verified=False,
                      scope="contract+tasks" if refs else "contract")
        record["pass"] = i
        try:
            candidate, details = module.apply(deepcopy(current))
            require(contract(candidate) == original, "changed the source semantic contract")
            for ref, before in zip(refs, observations):
                require(_observe(ref, candidate, before[0]) == before,
                        f"{ref.task()['name']}: changed plan length")
            current = candidate
            record.update(details=details, verified=True)
        except (ValueError, TypeError, KeyError, IndexError, AttributeError, RuntimeError) as exc:
            record.update(rollback=True, reason=str(exc))
        log.append(record)
    log.append({"total_rewrite_ms": (perf_counter() - start) * 1000,
                "source_observations": dict(zip(names, observations))})
    return RewriteArtifact(source, current.to_json(indent=None), json.dumps(log),
                           tuple(r.problem for r in refs))


def run_global_rewrite(sigma):
    artifact = compile_verified(sigma)
    return artifact.compiled(), artifact.log()


def run_task_pruning(sigma, task):
    return pass3_object_pruning.apply(sigma, task)


def run_full_rewrite(sigma, task=None):
    artifact = compile_verified(sigma, [task] if task is not None else [])
    current, log = artifact.compiled(), artifact.log()
    if task is not None:
        current, note = run_task_pruning(current, task)
        log.insert(-1, note)
    return current, log
