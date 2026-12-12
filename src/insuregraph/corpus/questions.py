"""Gold answers for the document golden questions, checked against the corpus (Milestone 7d).

``corpus/gold/document_questions.json`` binds GQ-015…GQ-019 to exact evidence clauses. The
checks make the gold answers *self-consistent* before any system is scored against them:

- every evidence clause exists in that document version;
- every expected fact is literally present in the evidence text (no fact without a source);
- for a policy-bound case, every cited policy wording is the version **in force on the
  policy's issue date** for the policy's product (ADR-0002) — the version-aware rule itself;
- an abstention case cites nothing, and its ``absent_terms`` really appear nowhere in the
  corpus (otherwise "abstain" would be the wrong gold answer).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from insuregraph.corpus.validate import CorpusReport

REQUIRED_QUESTIONS = ("GQ-015", "GQ-016", "GQ-017", "GQ-018", "GQ-019")


@dataclass(frozen=True)
class PolicyFacts:
    product_id: str
    issue_date: date


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def load_questions(corpus: Path) -> dict:
    return json.loads((corpus / "gold" / "document_questions.json").read_text(encoding="utf-8"))


def validate_questions(
    corpus: Path, report: CorpusReport, policies: dict[str, PolicyFacts]
) -> tuple[int, int, list[str]]:
    """Return (questions, cases, problems)."""
    problems: list[str] = []
    data = load_questions(corpus)
    questions = data.get("questions", [])
    ids = [q["id"] for q in questions]
    missing = [q for q in REQUIRED_QUESTIONS if q not in ids]
    if missing:
        problems.append(f"document_questions.json: missing {missing}")
    entries = {(e.doc_id, e.version): e for e in report.entries}
    corpus_text = " ".join(
        _norm(c.text).lower() for d in report.documents.values() for c in d.clauses
    )
    n_cases = 0
    for q in questions:
        for i, case in enumerate(q.get("cases", []), start=1):
            n_cases += 1
            where = f"{q['id']} case {i}"
            evidence, facts = case.get("evidence", []), case.get("facts", [])
            if case.get("abstain"):
                if evidence or facts:
                    problems.append(f"{where}: an abstention case cites no evidence and no facts")
                for term in case.get("absent_terms", []):
                    if term.lower() in corpus_text:
                        problems.append(
                            f"{where}: '{term}' does occur in the corpus; abstain is wrong"
                        )
                if not case.get("absent_terms"):
                    problems.append(f"{where}: list absent_terms to prove there is no evidence")
                continue
            if not evidence or not facts:
                problems.append(f"{where}: needs evidence and facts (or abstain: true)")
            texts = []
            for ev in evidence:
                doc = report.documents.get((ev["doc_id"], ev["version"]))
                clause = doc.clause(ev["clause_id"]) if doc else None
                if clause is None:
                    problems.append(f"{where}: no clause {ev['clause_id']} in "
                                    f"{ev['doc_id']} v{ev['version']}")  # fmt: skip
                    continue
                texts.append(_norm(clause.text))
            for fact in facts:
                if not any(_norm(fact) in t for t in texts):
                    problems.append(f"{where}: fact {fact!r} is not in any cited clause")
            policy_id = case.get("policy_id")
            if policy_id is None:
                continue
            policy = policies.get(policy_id)
            if policy is None:
                problems.append(f"{where}: policy {policy_id} not in policies.csv")
                continue
            for ev in evidence:
                entry = entries.get((ev["doc_id"], ev["version"]))
                if entry is None or entry.doc_type != "policy_wording":
                    continue
                if policy.product_id not in entry.products:
                    problems.append(f"{where}: {ev['doc_id']} is not a wording of "
                                    f"{policy.product_id} ({policy_id})")  # fmt: skip
                elif not entry.in_force(policy.issue_date):
                    same_doc = [e for e in report.entries if e.doc_id == entry.doc_id]
                    in_force = [e.version for e in same_doc if e.in_force(policy.issue_date)]
                    problems.append(
                        f"{where}: {policy_id} issued {policy.issue_date} is governed by "
                        f"{entry.doc_id} v{in_force}, not v{entry.version}"
                    )
    return len(questions), n_cases, problems
