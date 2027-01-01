"""Optional P2 negative path for the P1.5 indexed planner. No answer cache."""
from collections import defaultdict
from dataclasses import replace
from time import perf_counter

from src.core.local_proof import Certificate, Inconclusive, Meter, Rule, check_certificate
from src.core.search import ground_actions
from src.rewrite.locality import LocalSession


def _absent(atom):
    return atom[0].startswith("absent_")


def _original(atom):
    return atom[0][len("absent_"):], atom[1]


def _projection_rules(domain, objects, initial, meter):
    # Deliberately use the complete domain, not the planning index, filtered
    # instances or planner's reached states. A proof can need extra writers.
    choices = defaultdict(list)
    for x, t in sorted(objects.items()):
        for parent in domain[1][t]:
            choices[parent].append(x)
    complements = {name[7:] for name in domain[2] if name.startswith("absent_")}
    for name, args, pos, neg, add, delete in ground_actions(domain[3], choices):
        meter.charge()
        yes = frozenset(p for p in pos if not _absent(p))
        no = neg | frozenset(_original(p) for p in pos if _absent(p))
        for p in no:
            if p[0] in complements and ((p in initial) == (("absent_" + p[0], p[1]) in initial)):
                raise Inconclusive("bad_complement")
        plus = frozenset(p for p in add if not _absent(p))
        minus = frozenset(p for p in delete if not _absent(p))
        for effects, opposite in ((add, minus), (delete, plus)):
            if {_original(p) for p in effects if _absent(p)} != {
                    p for p in opposite if p[0] in complements}:
                raise Inconclusive("bad_complement")
        yield Rule(name, args, yes, no, plus, minus)


def build_certificate(domain, problem, version, meter):
    objects, raw_initial, positive, negative = problem
    initial = frozenset(p for p in raw_initial if not _absent(p))
    writers = defaultdict(list)
    for rule in _projection_rules(domain, objects, raw_initial, meter):
        for atom in rule.add | rule.delete:
            writers[atom].append(rule)
    todo = list(positive | negative)
    facts, chosen = set(), {}
    while todo:
        atom = todo.pop()
        if atom in facts:
            continue
        facts.add(atom)
        for rule in writers.get(atom, ()):
            if rule not in chosen:
                chosen[rule] = None
                todo.extend(rule.yes | rule.no)
    facts = frozenset(facts)
    stack = [initial & facts]
    states = set(stack)
    while stack:
        state = stack.pop()
        if positive <= state and negative.isdisjoint(state):
            raise Inconclusive("relaxed_goal")
        for r in chosen:
            meter.charge()
            if r.yes <= state and not r.no & state:
                nxt = ((state - r.delete) | r.add) & facts
                if nxt not in states:
                    states.add(nxt)
                    stack.append(nxt)
    return Certificate(version, frozenset(objects.items()), initial, positive, negative,
                       facts, frozenset(chosen), frozenset(states))


class ProofSession(LocalSession):
    """Only replace the exhaustion check. Keep the original search and positive replay."""

    def __init__(self, source):
        super().__init__(source, "indexed")
        self._version = object()

    def _propose(self, problem, meter):
        return build_certificate(self._parsed, problem, self._version, meter)

    def _on_certified(self, ref, proof):
        """Only independently checked negatives reach this hook."""

    def _verify(self, ref, problem, mode, result, limit, obs):
        def remaining():
            return max(0, limit - obs.dfs_checks - obs.build_checks - obs.proof_checks)

        if result.status != "exhausted" or mode == "mapping":
            return super()._verify(ref, problem, mode, result, remaining(), obs)

        meter = Meter(remaining() // 2)
        try:
            start = perf_counter()
            try:
                proof = self._propose(problem, meter)
                obs.proof_states = len(proof.states)
                obs.proof_rules = len(proof.rules)
            finally:
                obs.build_checks = meter.spent
                obs.build_ms = (perf_counter() - start) * 1000
            start = perf_counter()
            try:
                if check_certificate(ref.interpreter(), self._version, proof, meter) is not True:
                    raise Inconclusive("not_certified")
            finally:
                obs.proof_checks = meter.spent - obs.build_checks
                obs.check_ms = (perf_counter() - start) * 1000
        except (ValueError, KeyError, IndexError, AttributeError, TypeError) as exc:
            obs.proof_status = str(exc) if isinstance(exc, Inconclusive) else "malformed"
            start = perf_counter()
            checked = super()._verify(ref, problem, mode, result, remaining(), obs)
            obs.fallback_ms = (perf_counter() - start) * 1000
            return checked

        self._on_certified(ref, proof)
        obs.proof_status = "certified"
        return replace(result, status="unsolvable")
