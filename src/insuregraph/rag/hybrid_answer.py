"""Hybrid GraphRAG answers: graph facts + scoped clauses → the same local model (Milestone 13c).

The pipeline, per question:

1. resolve entities (``rag.entities``) → graph context with fact paths (``rag.graph_context``);
2. hybrid retrieval: version scope, relation pins, or the baseline fallback (``rag.hybrid``);
3. the model gets the numbered graph facts and the top-k clauses, and must cite what it uses.

Everything that is not the evidence is the M10 baseline's: model, temperature, seed, schema,
k, and the two abstention safeguards. The score threshold applies only when the graph gave no
facts: graph facts are exact records, not similarity matches, so a low clause score says
nothing about them.
"""

from __future__ import annotations

from dataclasses import dataclass

from insuregraph.rag.baseline import RagAnswer, select_contexts
from insuregraph.rag.generate import (
    HYBRID_SYSTEM_PROMPT,
    HYBRID_V2_SYSTEM_PROMPT,
    OllamaChat,
    build_hybrid_prompt,
)
from insuregraph.rag.graph_context import Fact, GraphContext
from insuregraph.rag.hybrid import HybridRetrieval

VARIANTS = ("v1", "v2")


@dataclass
class HybridAnswer:
    rag: RagAnswer  # contexts = graph facts ("G1", text) + clauses (key, chunk text)
    context: GraphContext
    retrieval: HybridRetrieval


def facts_for(ctx: GraphContext, retrieval: HybridRetrieval, variant: str) -> list[Fact]:
    """v1: every fact. v2: when diff clauses were pinned (the question named a relation, e.g.
    exclusions), drop the diff facts about other clauses (M13: GQ-018 over-citation).
    Fact IDs are kept, so G5 means the same fact in v1 and v2 reports."""
    if variant == "v1" or not (ctx.diff and retrieval.pins):
        return list(ctx.facts)
    return [f for f in ctx.facts if not f.clauses or any(k in retrieval.pins for k in f.clauses)]


def answer_hybrid(ctx: GraphContext, retrieval: HybridRetrieval, chat: OllamaChat, k: int = 5,
                  threshold: float = 0.75, variant: str = "v1") -> HybridAnswer:  # fmt: skip
    if variant not in VARIANTS:
        raise ValueError(f"variant must be one of {VARIANTS}")
    question = ctx.resolution.question
    clauses, scores = select_contexts(retrieval.hits, k)
    facts = [(f.fid, f.text) for f in facts_for(ctx, retrieval, variant)]
    contexts = facts + clauses
    if not facts and (not scores or scores[0] < threshold):
        rag = RagAnswer(question, contexts, scores, abstained_by="threshold", generated=None)
        return HybridAnswer(rag, ctx, retrieval)
    system = HYBRID_SYSTEM_PROMPT if variant == "v1" else HYBRID_V2_SYSTEM_PROMPT
    generated = chat.generate(question, contexts, system=system,
                              user=build_hybrid_prompt(question, facts, clauses))  # fmt: skip
    rag = RagAnswer(question, contexts, scores,
                    abstained_by="model" if generated.insufficient_evidence else None,
                    generated=generated)  # fmt: skip
    return HybridAnswer(rag, ctx, retrieval)
