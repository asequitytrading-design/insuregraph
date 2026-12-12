"""The baseline vector RAG pipeline (Milestone 10b): retrieve → threshold → generate.

Pure vector baseline (learner decision): the question text is embedded and the top-k clauses
are retrieved; nothing else (no graph lookup, no date filter). M13 adds the graph.

Abstention has two independent safeguards (learner decision):
1. **Score threshold** — if even the best clause is below ``threshold``, the model is not
   called. M10a showed answerable and unanswerable scores overlap, so the default (0.75) only
   rejects clearly off-topic questions (every answerable case scored ≥ 0.767).
2. **Model abstention** — the prompt requires ``insufficient_evidence`` when the clauses do
   not contain the answer.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from insuregraph.evaluation.retrieval import dedupe_by_clause
from insuregraph.rag.generate import INSUFFICIENT, Generated, OllamaChat

DEFAULT_K = 5
DEFAULT_THRESHOLD = 0.75


@dataclass
class RagAnswer:
    question: str
    contexts: list[tuple[str, str]]  # (clause key, chunk text) given to the model
    scores: list[float]
    abstained_by: str | None  # "threshold" | "model" | None
    generated: Generated | None
    retrieval_seconds: float = 0.0
    notes: list[str] = field(default_factory=list)

    @property
    def abstained(self) -> bool:
        return self.abstained_by is not None

    @property
    def answer(self) -> str:
        return INSUFFICIENT if self.generated is None else self.generated.answer

    @property
    def citations(self) -> list[str]:
        return [] if self.generated is None else self.generated.citations


def select_contexts(
    hits: list[dict[str, Any]], k: int
) -> tuple[list[tuple[str, str]], list[float]]:
    """Top-k distinct clauses (best chunk per clause), as (clause key, text)."""
    keys, scores = dedupe_by_clause(hits)
    best_text: dict[str, str] = {}
    for h in hits:
        best_text.setdefault(f"{h['doc_id']}@{h['version']}#{h['clause_id']}", h["text"])
    return [(key, best_text[key]) for key in keys[:k]], scores[:k]


def answer_question(
    question: str,
    hits: list[dict[str, Any]],
    chat: OllamaChat,
    k: int = DEFAULT_K,
    threshold: float = DEFAULT_THRESHOLD,
) -> RagAnswer:
    contexts, scores = select_contexts(hits, k)
    if not scores or scores[0] < threshold:
        return RagAnswer(question, contexts, scores, abstained_by="threshold", generated=None)
    generated = chat.generate(question, contexts)
    return RagAnswer(question, contexts, scores,
                     abstained_by="model" if generated.insufficient_evidence else None,
                     generated=generated)  # fmt: skip
