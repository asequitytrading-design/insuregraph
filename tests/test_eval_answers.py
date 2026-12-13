"""Tests for the baseline RAG pipeline and answer metrics (Milestone 10b). No model is called."""

from __future__ import annotations

import pytest

from insuregraph.evaluation.answers import (
    contains_fact,
    outcome,
    score_answer,
    summarise_answers,
)
from insuregraph.evaluation.goldset import EvalCase
from insuregraph.rag.baseline import RagAnswer, answer_question, select_contexts
from insuregraph.rag.generate import INSUFFICIENT, Generated, GenerationError, parse_generation

OWN1 = "PW-DIS-OWN@1#PW-DIS-OWN-4.1"
OWN1_TEXT = "The waiting period is 90 days from the date the disability began."
ANY1 = "PW-DIS-ANY@1#PW-DIS-ANY-4.1"
ANY1_TEXT = "The waiting period is 180 days."


def case(expect_abstain: bool = False, evidence=(OWN1,), facts=("90 days",)) -> EvalCase:
    return EvalCase(
        case_id="GQ-017#1", question_id="GQ-017", question="What waiting period applies?",
        kind="document", expect_abstain=expect_abstain,
        evidence=tuple(evidence) if not expect_abstain else (),
        facts=tuple(facts) if not expect_abstain else (),
    )  # fmt: skip


def rag(
    answer="The waiting period is 90 days.",
    citations=(OWN1,),
    insufficient=False,
    contexts=((OWN1, OWN1_TEXT), (ANY1, ANY1_TEXT)),
    abstained_by=None,
) -> RagAnswer:
    generated = None if abstained_by == "threshold" else Generated(
        answer=answer, citations=list(citations), insufficient_evidence=insufficient,
        prompt_tokens=300, output_tokens=20, seconds=2.0,
    )  # fmt: skip
    return RagAnswer("q", list(contexts), [0.8, 0.7], abstained_by=abstained_by,
                     generated=generated, retrieval_seconds=0.1)  # fmt: skip


def hit(key: str, score: float, text: str) -> dict:
    doc_version, clause = key.split("#")
    doc, version = doc_version.split("@")
    return {
        "doc_id": doc,
        "version": int(version),
        "clause_id": clause,
        "score": score,
        "text": text,
    }


class FakeChat:
    def __init__(self, generated: Generated) -> None:
        self.generated, self.calls = generated, 0

    def generate(self, question, contexts):
        self.calls += 1
        return self.generated


# ---- parsing the model's JSON ---------------------------------------------------------------


def test_parse_generation_reads_the_schema() -> None:
    raw = (
        '{"answer": "90 days", "citations": ["[PW-DIS-OWN@1#PW-DIS-OWN-4.1]"], '
        '"insufficient_evidence": false}'
    )
    assert parse_generation(raw) == ("90 days", [OWN1], False)


def test_parse_generation_treats_the_insufficient_phrase_as_abstention() -> None:
    raw = f'{{"answer": "{INSUFFICIENT}", "citations": [], "insufficient_evidence": false}}'
    assert parse_generation(raw)[2] is True


@pytest.mark.parametrize("raw", ["not json", '{"answer": "x"}', '{"answer": "x", "citations": 3}'])
def test_parse_generation_rejects_output_off_the_schema(raw: str) -> None:
    with pytest.raises(GenerationError):
        parse_generation(raw)


# ---- the pipeline's two abstention safeguards -----------------------------------------------


def test_below_the_threshold_the_model_is_never_called() -> None:
    chat = FakeChat(Generated("x", [], False))
    result = answer_question("q", [hit(OWN1, 0.70, OWN1_TEXT)], chat, threshold=0.75)
    assert result.abstained_by == "threshold" and chat.calls == 0 and result.answer == INSUFFICIENT


def test_the_model_can_abstain_on_its_own() -> None:
    chat = FakeChat(Generated(INSUFFICIENT, [], True))
    result = answer_question("q", [hit(OWN1, 0.80, OWN1_TEXT)], chat, threshold=0.75)
    assert result.abstained_by == "model" and chat.calls == 1


def test_contexts_are_one_per_clause_best_chunk_first() -> None:
    hits = [hit(OWN1, 0.9, "best chunk"), hit(OWN1, 0.8, "second chunk"), hit(ANY1, 0.7, ANY1_TEXT)]
    contexts, scores = select_contexts(hits, k=5)
    assert contexts == [(OWN1, "best chunk"), (ANY1, ANY1_TEXT)] and scores == [0.9, 0.7]


# ---- fact matching ----------------------------------------------------------------------------


def test_facts_match_regardless_of_case_spacing_and_quotes() -> None:
    assert contains_fact(
        "The insured is NOT   working in any occupation.", "not working in any occupation"
    )
    assert contains_fact("It’s “90 days”", "90 days")
    assert not contains_fact("It is 9 days", "90 days")
    assert not contains_fact("It is 190 days", "90 days")  # a number inside another number


# ---- outcomes ---------------------------------------------------------------------------------


def test_the_four_outcomes() -> None:
    assert outcome(case(), rag()) == "answered"
    assert outcome(case(), rag(answer=INSUFFICIENT, citations=(), insufficient=True,
                                abstained_by="model")) == "false_abstain"  # fmt: skip
    assert outcome(case(expect_abstain=True), rag(abstained_by="threshold")) == "correct_abstain"
    assert outcome(case(expect_abstain=True), rag()) == "unsupported_answer"


# ---- per-case scores --------------------------------------------------------------------------


def test_a_correct_cited_answer_scores_fully() -> None:
    s = score_answer(case(), rag())
    assert s.fact_recall == 1.0
    assert s.citation_recall_strict == 1.0 and s.citation_precision_strict == 1.0
    assert s.invented_citations == [] and s.facts_supported == 1.0


def test_citing_the_wrong_version_counts_only_version_blind() -> None:
    wrong_version = "PW-DIS-OWN@2#PW-DIS-OWN-4.1"
    r = rag(citations=(wrong_version,), contexts=((wrong_version, OWN1_TEXT),))
    s = score_answer(case(), r)
    assert s.citation_recall_strict == 0.0 and s.citation_recall_blind == 1.0


def test_a_citation_the_model_was_not_given_is_invented() -> None:
    s = score_answer(case(), rag(citations=(OWN1, "PW-X@1#PW-X-9.9")))
    assert s.invented_citations == ["PW-X@1#PW-X-9.9"]


def test_a_fact_not_in_any_cited_clause_is_unsupported() -> None:
    # the answer states 90 days but cites only the 180-day clause
    s = score_answer(case(), rag(citations=(ANY1,)))
    assert s.fact_recall == 1.0 and s.facts_supported == 0.0


def test_an_abstention_has_no_answer_scores() -> None:
    s = score_answer(case(expect_abstain=True), rag(abstained_by="threshold"))
    assert s.fact_recall is None and s.citation_recall_strict is None and s.facts_supported is None


# ---- summary ----------------------------------------------------------------------------------


def test_summary_counts_outcomes_accuracy_and_cost() -> None:
    results = [
        score_answer(case(), rag()),
        score_answer(case(expect_abstain=True), rag(abstained_by="threshold")),
        score_answer(case(expect_abstain=True), rag()),
    ]
    s = summarise_answers(results)
    assert s["cases"] == 3
    assert s["outcomes"] == {
        "answered": 1,
        "correct_abstain": 1,
        "unsupported_answer": 1,
        "false_abstain": 0,
    }
    assert s["abstention_accuracy"] == pytest.approx(2 / 3)
    assert s["fact_recall"] == 1.0
    assert s["model_calls"] == 2 and s["prompt_tokens"] == 600 and s["output_tokens"] == 40


# ---- report -----------------------------------------------------------------------------------


def test_report_shows_settings_summary_outcomes_and_every_case() -> None:
    from insuregraph.evaluation.answers import render_answer_report

    results = [
        score_answer(case(), rag()),
        score_answer(case(expect_abstain=True), rag(abstained_by="threshold")),
    ]
    text = render_answer_report(
        results, embed_model="bge-m3", llm_model="qwen3.5:9b", k=5, threshold=0.75, fetch=20
    )
    assert "qwen3.5:9b" in text and "threshold 0.75" in text and "top 5 clauses" in text
    assert "Abstention accuracy" in text and "Fact recall" in text and "Faithfulness" in text
    assert text.count("| GQ-017#1 |") == 2  # one row per case
    assert "correct_abstain" in text and "threshold" in text
    assert "The waiting period is 90 days." in text  # the answers themselves are shown


def test_graph_fact_citations_do_not_count_against_clause_citations() -> None:
    """M13c: graph facts are cited as G1, G2…; clause citation metrics ignore them."""
    answer = rag(citations=[OWN1, "G5"])
    answer.contexts.append(("G5", "Policy POL00255 is governed by PW-DIS-OWN@1"))
    s = score_answer(case(), answer)
    assert s.citation_precision_strict == 1.0 and s.citation_recall_strict == 1.0
    assert s.invented_citations == []
