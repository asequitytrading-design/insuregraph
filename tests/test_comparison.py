"""Tests for the M14 comparison: categories, changes, repeatability, review, report."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from insuregraph.evaluation import comparison as cmp
from insuregraph.evaluation.answers import AnswerScore
from insuregraph.evaluation.comparison_report import comparison_json, render_comparison
from insuregraph.evaluation.goldset import EvalCase, golden_set
from insuregraph.rag.baseline import RagAnswer
from insuregraph.rag.systems import SystemAnswer

REPO = Path(__file__).resolve().parents[1]


def case(cid: str = "GQ-017#1", abstain: bool = False) -> EvalCase:
    return EvalCase(cid, cid.split("#")[0], "q?", "document", abstain,
                    evidence=() if abstain else ("A@1#A-1",),
                    facts=() if abstain else ("90 days",))  # fmt: skip


def row(c: EvalCase, outcome: str, answer: str = "90 days", fact=1.0, cit=1.0,
        invented=()) -> cmp.CaseRun:  # fmt: skip
    s = AnswerScore(case=c, outcome=outcome, abstained_by=None, answer=answer,
                    citations=["A@1#A-1"], fact_recall=fact, citation_recall_strict=cit,
                    invented_citations=list(invented))  # fmt: skip
    return cmp.CaseRun(s, SystemAnswer(RagAnswer("q?", [], [], None, None)))


def test_every_golden_question_has_a_category() -> None:
    from insuregraph.ingestion.gate import run_quality_gate

    cases = golden_set(REPO / "corpus", REPO / "queries" / "golden",
                       run_quality_gate(REPO / "data").dataset, expectations="graph")  # fmt: skip
    assert all(cmp.category(c.question_id) != "uncategorised" for c in cases)
    assert cmp.category("GQ-005") == "structured: one entity"
    assert cmp.category("GQ-012") == "structured: portfolio"


def test_golden_set_hash_changes_with_expectations_not_with_order() -> None:
    a, b = case("GQ-017#1"), case("GQ-019#1", abstain=True)
    assert cmp.golden_set_sha256([a, b]) == cmp.golden_set_sha256([b, a])
    assert cmp.golden_set_sha256([a, b]) != cmp.golden_set_sha256([a, case("GQ-019#1")])


def test_compare_finds_regressions_and_improvements() -> None:
    c1, c2, c3 = case("GQ-016#1"), case("GQ-005#1"), case("GQ-019#1", abstain=True)
    ref = [row(c1, "false_abstain", fact=None, cit=None), row(c2, "answered", fact=1.0),
           row(c3, "correct_abstain", fact=None, cit=None)]  # fmt: skip
    cand = [row(c1, "answered"), row(c2, "answered", fact=0.5, invented=("G9",)),
            row(c3, "unsupported_answer", fact=None, cit=None)]  # fmt: skip
    changes = {(c.case_id, c.kind, c.metric) for c in cmp.compare(ref, cand)}
    assert changes == {
        ("GQ-016#1", "improvement", "outcome"),
        ("GQ-005#1", "regression", "fact_recall"),
        ("GQ-005#1", "regression", "invented_citations"),
        ("GQ-019#1", "regression", "outcome"),
    }


def test_compare_refuses_misaligned_cases() -> None:
    with pytest.raises(ValueError, match="case order"):
        cmp.compare([row(case("GQ-001#1"), "answered")], [row(case("GQ-002#1"), "answered")])


def test_stability_compares_outcome_answer_and_citations_across_runs() -> None:
    c1, c2 = case("GQ-001#1"), case("GQ-002#1")
    run1 = {"hybrid": [row(c1, "answered", "Yes"), row(c2, "answered", "POL1")]}
    run2 = {"hybrid": [row(c1, "answered", "yes "), row(c2, "answered", "POL2")]}
    (s,) = cmp.stability([run1, run2])
    assert (s.stable, s.total, s.unstable) == (1, 2, ["GQ-002#1"])  # case/space-insensitive


def test_review_verdicts_are_tied_to_the_answer_text(tmp_path: Path) -> None:
    r = row(case(), "answered", "90 days")
    path = tmp_path / "review.csv"
    path.write_text("case_id,system,answer_sha256,verdict,note\n"
                    f"GQ-017#1,hybrid,{cmp.answer_sha256('90 days')},correct,\n"
                    "GQ-017#1,baseline,000000000000,partly,old\n", encoding="utf-8")  # fmt: skip
    review = cmp.load_review(path)
    assert cmp.verdict_for(review, r, "hybrid") == "correct"
    assert cmp.verdict_for(review, r, "baseline") == "stale"
    todo = cmp.review_template({"hybrid": [r], "baseline": [r]}, review)
    assert [(t["system"], t["verdict"]) for t in todo] == [("baseline", "")]
    path.write_text("case_id,system,answer_sha256,verdict,note\nX,hybrid,abc,great,\n",
                    encoding="utf-8")  # fmt: skip
    with pytest.raises(ValueError, match="great"):
        cmp.load_review(path)


def test_report_and_json_hold_categories_changes_stability_and_inputs() -> None:
    c1, c2 = case("GQ-005#1"), case("GQ-019#1", abstain=True)
    run = {"baseline": [row(c1, "false_abstain", "", None, None),
                        row(c2, "correct_abstain", "", None, None)],
           "hybrid": [row(c1, "answered", "None"),
                      row(c2, "correct_abstain", "", None, None)]}  # fmt: skip
    stab = cmp.stability([run, run])
    inputs = {"code": {"commit": "abc"}, "cases": 2}
    md = render_comparison([run, run], stab, inputs, {})
    assert "| structured: one entity | 1 | 0 / 1 |" in md
    assert "| GQ-005#1 | structured: one entity | outcome | false_abstain → answered |" in md
    assert "**1 improvement(s), 0 regression(s).**" in md
    assert "| hybrid | 2 / 2 | — |" in md and '`{"commit": "abc"}`' in md
    doc = json.loads(comparison_json([run, run], stab, inputs, {}))
    assert len(doc["runs"]) == 2 and doc["runs"][0]["hybrid"][0]["verdict"] == ""
    assert doc["changes"]["hybrid vs baseline"][0]["metric"] == "outcome"


def test_eval_compare_help(capsys: pytest.CaptureFixture[str]) -> None:
    from insuregraph.cli import main

    with pytest.raises(SystemExit) as exc:
        main(["eval", "compare", "--help"])
    out = capsys.readouterr().out
    assert exc.value.code == 0
    assert all(o in out for o in ("--repeat", "--review", "--report"))


def test_provisional_verdicts_are_marked_and_counted(tmp_path: Path) -> None:
    c = case("GQ-016#1")
    r = row(c, "answered", "Disabled (own occupation)", fact=0.0)
    review_csv = tmp_path / "review.csv"
    review_csv.write_text(
        "case_id,system,answer_sha256,verdict,note\n"
        f"GQ-016#1,hybrid,{cmp.answer_sha256(r.score.answer)},wrong,"
        "PROVISIONAL (Claude): title only\n", encoding="utf-8")  # fmt: skip
    review = cmp.load_review(review_csv)
    assert cmp.is_provisional(review, r, "hybrid")
    run = {"baseline": [row(c, "false_abstain", "", None, None)], "hybrid": [r]}
    md = render_comparison([run], cmp.stability([run]), {}, review)
    assert "| wrong (provisional) |" in md
    assert "| hybrid | 0 | 0 | 1 | 1 | 0 | 0 |" in md
    doc = json.loads(comparison_json([run], cmp.stability([run]), {}, review))
    assert doc["runs"][0]["hybrid"][0]["verdict_provisional"] is True


def test_pairs_compare_every_system_with_the_baseline_and_each_variant_with_its_predecessor(
) -> None:  # fmt: skip
    assert cmp.comparison_pairs(["baseline", "hybrid", "hybrid-v2"]) == [
        ("baseline", "hybrid"), ("baseline", "hybrid-v2"), ("hybrid", "hybrid-v2")]  # fmt: skip
    assert cmp.comparison_pairs(["baseline", "hybrid"]) == [("baseline", "hybrid")]
