"""The full golden set as evaluation cases (Milestone 10).

One list of cases, used by every system we compare (vector baseline now, GraphRAG in M13):

- **document cases** (GQ-015…GQ-019) from ``corpus/gold/document_questions.json``: gold
  evidence clauses (version-specific), gold facts, or an expected abstention. "policy X / Y"
  in the question template is replaced by the case's real policy ID;
- **structured cases** (GQ-001…GQ-014) from the M6 query pack, with their oracle answers. They
  have no document evidence: a documents-only system should abstain on them, and answering them
  anyway is measured as an unsupported answer.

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


def structured_cases(pack_dir: Path, dataset: Any) -> list[EvalCase]:
    cases = []
    for q in load_pack(pack_dir):
        if not q.id.startswith("GQ-"):
            continue  # exploration queries (EX-*) are not golden questions
        params = q.cases[0]  # the case named in the question
        cases.append(EvalCase(
            case_id=f"{q.id}#1", question_id=q.id, question=q.question, kind="structured",
            expect_abstain=True,  # a documents-only system has no evidence for these
            structured_answer=tuple(ORACLES[q.id](dataset, **params)),
        ))  # fmt: skip
    return cases


def golden_set(corpus: Path, pack_dir: Path, dataset: Any) -> list[EvalCase]:
    cases = structured_cases(pack_dir, dataset) + document_cases(corpus)
    return sorted(cases, key=lambda c: c.case_id)
