"""Tests for hybrid GraphRAG answers and their evaluation (Milestone 13c)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from insuregraph.evaluation.answers import score_answer
from insuregraph.evaluation.goldset import (
    GRAPH_ANSWERABLE,
    NO_CLAIMS,
    EvalCase,
    structured_cases,
    structured_facts,
)
from insuregraph.evaluation.hybrid_answers import render_answer_comparison
from insuregraph.rag.entities import Resolution
from insuregraph.rag.generate import HYBRID_SYSTEM_PROMPT, Generated, build_hybrid_prompt
from insuregraph.rag.graph_context import GraphContext
from insuregraph.rag.hybrid import HybridRetrieval
from insuregraph.rag.hybrid_answer import answer_hybrid

REPO = Path(__file__).resolve().parents[1]
KEY = "PW-X@1#PW-X-4.1"


@pytest.fixture(scope="module")
def dataset():
    from insuregraph.ingestion.gate import run_quality_gate

    return run_quality_gate(REPO / "data").dataset


# ---- expectations (decision 1a) ------------------------------------------------------------


def test_structured_facts_come_from_the_oracle_rows() -> None:
    assert structured_facts("GQ-001", [{"policy_id": "POL00075"}, {"policy_id": "POL00199"}]
                            ) == ("POL00075", "POL00199")  # fmt: skip
    assert structured_facts("GQ-004", []) == (NO_CLAIMS,)
    assert structured_facts("GQ-005", [{"claim_id": "CLM1", "claim_status": "PAID",
                                        "requested_amount_minor": 253111362}]
                            ) == ("CLM1", "PAID", "2,531,113.62")  # fmt: skip
    assert structured_facts("GQ-006", [{"beneficiary_name": "N M", "allocation_bp": 5369}]
                            ) == ("N M", "53.69%")  # fmt: skip
    assert structured_facts("GQ-007", [{"total_bp": 10000}]) == ("100",)


def test_graph_expectations_split_anchored_from_portfolio_questions(dataset) -> None:
    pack = REPO / "queries" / "golden"
    documents = structured_cases(pack, dataset)
    graph = structured_cases(pack, dataset, expectations="graph")
    assert all(c.expect_abstain and not c.facts for c in documents)  # M10 unchanged
    answerable = {c.question_id for c in graph if not c.expect_abstain}
    assert answerable == set(GRAPH_ANSWERABLE)
    assert all(c.facts for c in graph if not c.expect_abstain)
    gq002 = next(c for c in graph if c.question_id == "GQ-002")
    assert gq002.facts == ("CUST0074", "Nisha Das")
    with pytest.raises(ValueError, match="expectations"):
        structured_cases(pack, dataset, expectations="vibes")


# ---- the prompt ----------------------------------------------------------------------------


def test_facts_and_clauses_share_one_citation_layout() -> None:
    prompt = build_hybrid_prompt("q?", [("G1", "fact")], [(KEY, "clause text")])
    assert "[G1]\nfact" in prompt and f"[{KEY}]\nclause text" in prompt
    assert prompt.index("Graph facts:") < prompt.index("Clauses:") < prompt.index("Question:")
    assert "never the text that follows it" in HYBRID_SYSTEM_PROMPT
    assert "(none)" in build_hybrid_prompt("q?", [], [])


# ---- the pipeline with a fake model --------------------------------------------------------


class Chat:
    model = "fake"

    def __init__(self, answer: str = "90 days", citations=(KEY,), insufficient=False) -> None:
        self.reply = Generated(answer, list(citations), insufficient, 100, 10, 0.5)
        self.calls: list[dict[str, Any]] = []

    def generate(self, question, contexts, *, system, user):
        self.calls.append({"contexts": contexts, "system": system, "user": user})
        return self.reply


def _ctx(facts: int = 1) -> GraphContext:
    ctx = GraphContext(Resolution("What waiting period applies to policy POL00255?"))
    for i in range(facts):
        ctx.add(f"fact {i}", f"(:Policy)-[:R{i}]->()")
    return ctx


def _retrieval(score: float, mode: str = "scoped") -> HybridRetrieval:
    hit = {"doc_id": "PW-X", "version": 1, "clause_id": "PW-X-4.1", "score": score,
           "text": "90 days of continuous disability", "source": "vector"}  # fmt: skip
    return HybridRetrieval("q", mode, [hit])


def test_graph_facts_bypass_the_score_threshold() -> None:
    chat = Chat()
    ans = answer_hybrid(_ctx(), _retrieval(0.10), chat, threshold=0.75)
    assert ans.rag.abstained_by is None and len(chat.calls) == 1
    assert [k for k, _ in ans.rag.contexts] == ["G1", KEY]
    assert chat.calls[0]["system"] == HYBRID_SYSTEM_PROMPT


def test_without_facts_the_threshold_still_applies() -> None:
    chat = Chat()
    ans = answer_hybrid(_ctx(facts=0), _retrieval(0.10, "fallback"), chat, threshold=0.75)
    assert ans.rag.abstained_by == "threshold" and chat.calls == []


def test_model_abstention_is_recorded() -> None:
    ans = answer_hybrid(_ctx(), _retrieval(0.9), Chat("INSUFFICIENT_EVIDENCE", (), True))
    assert ans.rag.abstained_by == "model"


# ---- the comparison report -----------------------------------------------------------------


def test_report_shows_paths_for_facts_chunks_for_clauses_and_flags_invented() -> None:
    case = EvalCase("GQ-017#1", "GQ-017", "What waiting period applies to policy POL00255?",
                    "document", False, evidence=(KEY,), facts=("90 days",))  # fmt: skip
    ans = answer_hybrid(_ctx(), _retrieval(0.9), Chat(citations=("G1", KEY, "G9")))
    hyb = score_answer(case, ans.rag)
    base = score_answer(case, ans.rag)  # stands in for the baseline here
    report = render_answer_comparison([base], [(hyb, ans)], embed_model="e", llm_model="m",
                                      k=5, threshold=0.75, fetch=20)  # fmt: skip
    assert "- Cited **G1** (graph): fact 0  \n  path: `(:Policy)-[:R0]->()`" in report
    assert f'- Cited **`{KEY}`** (clause, vector): "90 days of continuous disability"' in report
    assert "- Cited **`G9`**: INVENTED (never given to the model)" in report
    assert hyb.invented_citations == ["G9"]
    assert hyb.citation_recall_strict == 1.0  # G-keys do not affect clause citation metrics


# ---- hybrid v2 (M14a-2) --------------------------------------------------------------------


def _diff_ctx() -> tuple[GraphContext, HybridRetrieval]:
    ctx = GraphContext(Resolution("Which exclusions changed between versions 1 and 2?"))
    ctx.add("PW-CI-PLUS@2 is version 2", "(:Document)-[:HAS_VERSION]->()")
    ctx.add("1.1 changed", "p", ("PW-CI-PLUS@2#PW-CI-PLUS-1.1", "PW-CI-PLUS@1#PW-CI-PLUS-1.1"))
    ctx.add("5.2 changed", "p", ("PW-CI-PLUS@2#PW-CI-PLUS-5.2", "PW-CI-PLUS@1#PW-CI-PLUS-5.2"))
    ctx.diff = [{"change": "changed"}]
    ret = HybridRetrieval("q", "scoped", [], pins={"PW-CI-PLUS@2#PW-CI-PLUS-5.2": "EXCLUDES"})
    return ctx, ret


def test_v2_keeps_only_diff_facts_about_pinned_clauses_and_keeps_their_ids() -> None:
    from insuregraph.rag.hybrid_answer import facts_for

    ctx, ret = _diff_ctx()
    assert [f.fid for f in facts_for(ctx, ret, "v1")] == ["G1", "G2", "G3"]
    assert [f.fid for f in facts_for(ctx, ret, "v2")] == ["G1", "G3"]  # G2 (1.1) dropped
    ret.pins = {}
    assert len(facts_for(ctx, ret, "v2")) == 3  # nothing pinned: nothing to filter by


def test_v2_uses_the_v1_prompt_plus_two_rules() -> None:
    from insuregraph.rag.generate import HYBRID_V2_SYSTEM_PROMPT

    assert HYBRID_V2_SYSTEM_PROMPT.startswith(HYBRID_SYSTEM_PROMPT)
    assert "there are none" in HYBRID_V2_SYSTEM_PROMPT
    assert "not only a title" in HYBRID_V2_SYSTEM_PROMPT
    chat = Chat()
    answer_hybrid(_ctx(), _retrieval(0.9), chat, variant="v2")
    assert chat.calls[0]["system"] == HYBRID_V2_SYSTEM_PROMPT
    with pytest.raises(ValueError, match="variant"):
        answer_hybrid(_ctx(), _retrieval(0.9), chat, variant="v3")


def test_hybrid_system_names_keep_v1_reviews_valid() -> None:
    from insuregraph.rag.entities import Lexicon
    from insuregraph.rag.systems import HybridSystem, Settings

    s = Settings(None, "db", None, None)
    assert HybridSystem(s, Lexicon((), ())).name == "hybrid"
    assert HybridSystem(s, Lexicon((), ()), variant="v2").name == "hybrid-v2"
