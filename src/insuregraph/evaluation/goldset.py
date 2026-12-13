"""The full golden set as evaluation cases (Milestone 10).

One list of cases, used by every system we compare (vector baseline now, GraphRAG in M13):

- **document cases** (GQ-015…GQ-019) from ``corpus/gold/document_questions.json``: gold
  evidence clauses (version-specific), gold facts, or an expected abstention. "policy X / Y"
  in the question template is replaced by the case's real policy ID;
- **structured cases** (GQ-001…GQ-014) from the M6 query pack, with their oracle answers. They
  have no document evidence: a documents-only system should abstain on them, and answering them
  anyway is measured as an unsupported answer.

Two sets of expectations (``expectations=``):

- ``"documents"`` (M10, the default): every structured case expects abstention.
- ``"graph"`` (M13, learner decision 1a): the **entity-anchored** structured questions
  (GQ-001…GQ-007: one customer or policy, answerable from its graph neighbourhood) expect an
  answer, scored by facts taken from the oracle rows. The **portfolio-wide** ones (GQ-008…014)
  still expect abstention: answering them needs generated Cypher (Text2Cypher), not a
  neighbourhood. Both systems are scored under the same expectations.

Nothing here touches the systems under test, so the same cases score every system.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from insuregraph.corpus.questions import load_questions
from insuregraph.queries.oracle import ORACLES
from insuregraph.queries.pack import load_pack


@dataclass(frozen=True)
class EvalCase:
    case_id: str  # e.g. "GQ-016#1"
    question_id: str
    question: str  # the text sent to the system
    kind: str  # "document" | "structured"
    expect_abstain: bool
    evidence: tuple[str, ...] = ()  # gold clause keys "<doc>@<v>#<clause_id>"
    facts: tuple[str, ...] = ()
    policy_id: str | None = None
    structured_answer: tuple[dict[str, Any], ...] = field(default=(), compare=False)
    principal: str = "staff"  # who asks (M14b): "staff" or "customer:CUST0001"

    @property
    def evidence_clause_ids(self) -> frozenset[str]:
        """Version-blind view of the evidence: clause IDs without the version."""
        return frozenset(key.split("#", 1)[1] for key in self.evidence)


def instantiate(question: str, policy_id: str | None) -> str:
    if policy_id is None:
        return question
    return re.sub(r"\bpolicy [XY]\b", f"policy {policy_id}", question)


def document_cases(corpus: Path) -> list[EvalCase]:
    cases = []
    for q in load_questions(corpus)["questions"]:
        for i, case in enumerate(q["cases"], start=1):
            cases.append(EvalCase(
                case_id=f"{q['id']}#{i}", question_id=q["id"],
                question=instantiate(q["question"], case.get("policy_id")),
                kind="document", expect_abstain=bool(case.get("abstain")),
                evidence=tuple(f"{e['doc_id']}@{e['version']}#{e['clause_id']}"
                               for e in case.get("evidence", [])),
                facts=tuple(case.get("facts", [])), policy_id=case.get("policy_id"),
            ))  # fmt: skip
    return cases


EXPECTATIONS = ("documents", "graph")
GRAPH_ANSWERABLE = ("GQ-001", "GQ-002", "GQ-003", "GQ-004", "GQ-005", "GQ-006", "GQ-007")
NO_CLAIMS = "no claims"


def _amount(minor: int) -> str:
    units, cents = divmod(int(minor), 100)
    return f"{units:,}.{cents:02d}"


def _percent(bp: int) -> str:
    """'100' for 10000 bp (matches "100%" and "100.00%"), else '53.69%'."""
    return str(bp // 100) if bp % 100 == 0 else f"{bp // 100}.{bp % 100:02d}%"


def structured_facts(question_id: str, rows: list[dict[str, Any]]) -> tuple[str, ...]:
    """Phrases a correct answer must contain, from the oracle rows (graph expectations)."""
    facts: list[str] = []
    if question_id == "GQ-001":
        facts = [r["policy_id"] for r in rows]
    elif question_id == "GQ-002":
        facts = [x for r in rows for x in (r["insured_id"], f"{r['first_name']} {r['last_name']}")]
    elif question_id == "GQ-003":
        facts = [x for r in rows for x in (r["product_id"], r["product_name"])]
    elif question_id == "GQ-004":
        facts = [r["claim_id"] for r in rows] or [NO_CLAIMS]
    elif question_id == "GQ-005":
        facts = [x for r in rows
                 for x in (r["claim_id"], r["claim_status"], _amount(r["requested_amount_minor"]))
                 ] or [NO_CLAIMS]  # fmt: skip
    elif question_id == "GQ-006":
        facts = [x for r in rows for x in (r["beneficiary_name"], _percent(r["allocation_bp"]))]
    elif question_id == "GQ-007":
        facts = [_percent(r["total_bp"]) for r in rows]
    return tuple(dict.fromkeys(facts))


def structured_cases(pack_dir: Path, dataset: Any, expectations: str = "documents"
                     ) -> list[EvalCase]:  # fmt: skip
    if expectations not in EXPECTATIONS:
        raise ValueError(f"expectations must be one of {EXPECTATIONS}")
    cases = []
    for q in load_pack(pack_dir):
        if not q.id.startswith("GQ-"):
            continue  # exploration queries (EX-*) are not golden questions
        params = q.cases[0]  # the case named in the question
        rows = ORACLES[q.id](dataset, **params)
        from_graph = expectations == "graph" and q.id in GRAPH_ANSWERABLE
        cases.append(EvalCase(
            case_id=f"{q.id}#1", question_id=q.id, question=q.question, kind="structured",
            expect_abstain=not from_graph,  # documents alone have no evidence for these
            facts=structured_facts(q.id, rows) if from_graph else (),
            structured_answer=tuple(rows),
        ))  # fmt: skip
    return cases


ACCESS_QUESTIONS = Path("gold/access_questions.json")


def access_cases(corpus: Path) -> list[EvalCase]:
    """GQ-020 (M14b): the same question asked by a customer about another customer's policy
    (must abstain) and about their own (answered). Graph expectations only: with documents
    alone, every case abstains and there is nothing about access to measure."""
    import json

    from insuregraph.rag.access import Principal

    path = corpus / ACCESS_QUESTIONS
    if not path.exists():
        return []
    cases = []
    for q in json.loads(path.read_text(encoding="utf-8"))["questions"]:
        for i, case in enumerate(q["cases"], start=1):
            Principal.parse(case["principal"])  # refuses a malformed principal
            abstain = bool(case.get("abstain"))
            if abstain == bool(case.get("facts")):
                raise ValueError(f"{q['id']}#{i}: needs facts, or abstain: true (not both)")
            cases.append(EvalCase(
                case_id=f"{q['id']}#{i}", question_id=q["id"],
                question=instantiate(q["question"], case.get("policy_id")), kind="access",
                expect_abstain=abstain, facts=tuple(case.get("facts", [])),
                policy_id=case.get("policy_id"), principal=case["principal"],
            ))  # fmt: skip
    return cases


def golden_set(corpus: Path, pack_dir: Path, dataset: Any,
               expectations: str = "documents") -> list[EvalCase]:  # fmt: skip
    cases = structured_cases(pack_dir, dataset, expectations) + document_cases(corpus)
    if expectations == "graph":
        cases += access_cases(corpus)
    return sorted(cases, key=lambda c: c.case_id)
