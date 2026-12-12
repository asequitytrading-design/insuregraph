"""Tests for the golden evaluation set and retrieval metrics (Milestone 10a)."""

from __future__ import annotations

from pathlib import Path

import pytest

from insuregraph.evaluation.goldset import EvalCase, golden_set, instantiate
from insuregraph.evaluation.retrieval import (
    dedupe_by_clause,
    metrics,
    render_report,
    score_case,
    summarise,
)
from insuregraph.ingestion.gate import run_quality_gate

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def cases():
    dataset = run_quality_gate(REPO / "data").dataset
    return golden_set(REPO / "corpus", REPO / "queries" / "golden", dataset)


def hit(key: str, score: float) -> dict:
    doc_version, clause = key.split("#")
    doc, version = doc_version.split("@")
    return {"doc_id": doc, "version": int(version), "clause_id": clause, "score": score}


# ---- golden set ------------------------------------------------------------------------------


def test_golden_set_covers_every_question(cases) -> None:
    ids = {c.question_id for c in cases}
    assert ids == {f"GQ-{i:03d}" for i in range(1, 20)}
    assert len(cases) == 22  # 14 structured + 8 document cases
    assert sum(1 for c in cases if c.evidence) == 7


def test_structured_questions_expect_abstention_from_documents(cases) -> None:
    structured = [c for c in cases if c.kind == "structured"]
    assert len(structured) == 14 and all(c.expect_abstain and not c.evidence for c in structured)
    gq001 = next(c for c in structured if c.question_id == "GQ-001")
    assert [r["policy_id"] for r in gq001.structured_answer] == ["POL00075", "POL00199"]


def test_policy_placeholders_are_filled(cases) -> None:
    gq016 = [c for c in cases if c.question_id == "GQ-016"]
    assert [c.policy_id for c in gq016] == ["POL00333", "POL00199"]
    assert "policy POL00333 (a PR_DIS_OWN policy)" in gq016[0].question
    assert gq016[0].evidence == ("PW-DIS-OWN@1#PW-DIS-OWN-2.1",)
    assert instantiate("What applies to policy Y?", "POL1") == "What applies to policy POL1?"
    assert instantiate("No policy here", None) == "No policy here"


def test_abstention_case(cases) -> None:
    gq019 = next(c for c in cases if c.question_id == "GQ-019")
    assert gq019.expect_abstain and gq019.evidence == () and gq019.facts == ()


# ---- metrics ---------------------------------------------------------------------------------


def test_metrics_by_hand() -> None:
    ranked = ["a", "b", "c", "d"]
    m = metrics(ranked, {"b", "d", "z"}, ks=(1, 3))
    assert m["precision@1"] == 0 and m["recall@1"] == 0
    assert m["precision@3"] == pytest.approx(1 / 3) and m["recall@3"] == pytest.approx(1 / 3)
    assert m["mrr"] == 0.5
    assert metrics([], {"a"}, ks=(1,))["mrr"] == 0.0


def test_dedupe_keeps_best_rank_per_clause() -> None:
    keys, scores = dedupe_by_clause([hit("D@1#D-1.1", 0.9), hit("D@1#D-1.1", 0.8),
                                      hit("D@1#D-1.2", 0.7)])  # fmt: skip
    assert keys == ["D@1#D-1.1", "D@1#D-1.2"] and scores == [0.9, 0.7]


def test_strict_vs_version_blind() -> None:
    """The wrong version first: strict misses at rank 1, version-blind counts it."""
    case = EvalCase("Q#1", "Q", "q", "document", False, evidence=("D@2#D-4.1",))
    result = score_case(case, [hit("D@1#D-4.1", 0.9), hit("D@2#D-4.1", 0.89)])
    assert result.strict["mrr"] == 0.5 and result.blind["mrr"] == 1.0
    assert result.strict["recall@1"] == 0 and result.blind["recall@1"] == 1.0


def test_summary_separates_answerable_and_abstain_scores() -> None:
    answer = EvalCase("A#1", "A", "q", "document", False, evidence=("D@1#D-1.1",))
    abstain = EvalCase("B#1", "B", "q", "document", True)
    results = [score_case(answer, [hit("D@1#D-1.1", 0.8)]),
               score_case(abstain, [hit("D@1#D-1.2", 0.7)])]  # fmt: skip
    s = summarise(results)
    assert s["cases_with_evidence"] == 1 and s["strict"]["mrr"] == 1.0
    assert s["top_score_answerable"]["max"] == 0.8 and s["top_score_unanswerable"]["min"] == 0.7
    report = render_report(results, "bge-m3", "insuregraph_chunk_bge_m3", 20)
    assert "| mrr | 1.000 | 1.000 |" in report and "| B#1 | abstain |" in report
