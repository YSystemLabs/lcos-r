"""Executable schema, round-trip and independent task checks."""
from dataclasses import dataclass, field
from time import perf_counter
from typing import Dict, List

from src.core import SemanticSignature
from src.core.pddl_generator import generate_domain
from src.core.planning import plan_checked
from src.core.reference import Reference
from src.core.search import parse_domain
from src.core.validation import check_signature, require


@dataclass
class TestResult:
    """单条测试结果。"""
    name: str
    passed: bool
    level: str        # "T0", "T1", "T2"
    elapsed_ms: float = 0.0
    detail: str = ""

    def to_dict(self):
        return {"name": self.name, "passed": self.passed, "level": self.level,
                "elapsed_ms": round(self.elapsed_ms, 3), "detail": self.detail}


@dataclass
class TestSuiteResult:
    """测试套件运行结果。"""
    results: List[TestResult] = field(default_factory=list)

    @property
    def total(self): return len(self.results)
    @property
    def passed(self): return sum(1 for r in self.results if r.passed)
    @property
    def failed(self): return self.total - self.passed
    @property
    def pass_rate(self): return self.passed / self.total if self.total else 0.0
    @property
    def total_ms(self): return sum(r.elapsed_ms for r in self.results)

    def by_level(self, level: str) -> List[TestResult]:
        return [r for r in self.results if r.level == level]

    def pass_rate_by_level(self, level: str) -> float:
        lvl = self.by_level(level)
        return sum(1 for r in lvl if r.passed) / len(lvl) if lvl else 0.0

    def summary(self) -> Dict:
        return {
            "total": self.total, "passed": self.passed, "failed": self.failed,
            "pass_rate": round(self.pass_rate, 4),
            "total_ms": round(self.total_ms, 2),
            "T0": {"total": len(self.by_level("T0")), "pass_rate": round(self.pass_rate_by_level("T0"), 4)},
            "T1": {"total": len(self.by_level("T1")), "pass_rate": round(self.pass_rate_by_level("T1"), 4)},
            "T2": {"total": len(self.by_level("T2")), "pass_rate": round(self.pass_rate_by_level("T2"), 4)},
        }

    def to_dict(self):
        return {"summary": self.summary(), "results": [r.to_dict() for r in self.results]}


def _check(name, level, fn):
    start = perf_counter()
    try:
        detail, passed = fn(), True
    except (ValueError, TypeError, KeyError, AttributeError, IndexError) as exc:
        detail, passed = str(exc), False
    return TestResult(name, passed, level, (perf_counter() - start) * 1000, detail or "")


def run_q_star(sigma):
    def parse():
        _, _, _, actions = parse_domain(generate_domain(sigma))
        require(set(actions) == set(sigma.A_t), "lost actions in PDDL")

    def round_trip():
        import json
        rebuilt = SemanticSignature.from_dict(json.loads(sigma.to_json()))
        require(rebuilt.to_dict() == sigma.to_dict(), "lossy signature serialization")

    return TestSuiteResult([_check("signature", "T0", lambda: check_signature(sigma)),
                            _check("pddl", "T0", parse),
                            _check("round_trip", "T1", round_trip)])


def run_q_task(sigma, tasks, *, source):
    """The caller supplies the uncompiled source. Unknowns never pass."""
    suite = TestSuiteResult()
    for task in tasks:
        def observe():
            ref = Reference.capture(source, task)
            r = plan_checked(ref, sigma)
            require(r.status in {"verified", "unsolvable"}
                    and r.status == task.get("expected_status", "verified"),
                    f"{r.status}: {r.reason}")
            if "expected_length" in task:
                require(r.status == "verified" and len(r.plan) == task["expected_length"],
                        f"unexpected length {len(r.plan)}")
            return r.status

        suite.results.append(_check(task["name"], "T2", observe))
    return suite


def run_q_t(sigma, tasks, *, source):
    suite = run_q_star(sigma)
    suite.results.extend(run_q_task(sigma, tasks, source=source).results)
    return suite
