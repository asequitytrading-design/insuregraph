"""Tests for the M11 extraction gold and scoring harness (step 1: no extractor yet)."""

from __future__ import annotations

from pathlib import Path

import pytest

from insuregraph.evaluation.extraction import load_gold, prf, score_extraction
from insuregraph.extraction.model import (
    ConceptLink,
    Extraction,
    ProductLink,
    ReviewItem,
    clause_key,
)

REPO = Path(__file__).resolve().parents[1]

DEF = "PW-DIS-OWN@1#PW-DIS-OWN-2.1"  # gold: OwnOccupation DEFINES (in the corpus gold)


@pytest.fixture(scope="module")
def gold():
    return load_gold(REPO / "corpus")


# ---- the gold, as counted independently --------------------------------------------------------


def test_gold_has_every_clause_and_link(gold) -> None:
    assert len(gold.clauses) == 139
    assert len(gold.unannotated) == 22
    assert len(gold.concepts) == 138
    assert len({link.clause for link in gold.concepts}) == 117


def test_the_closed_vocabulary_is_41_concepts(gold) -> None:
    assert len(gold.vocabulary) == 41
    # ontology 1.2.0 (M12a) added the 34 proposed concepts, so the gold now uses class names only
    assert not any(c.startswith("proposed:") for c in gold.vocabulary)
    assert "OwnOccupation" in gold.vocabulary and "WaitingPeriod" in gold.vocabulary


def test_single_product_documents_link_every_clause_implicitly(gold) -> None:
    assert len(gold.products) == 175  # 55 explicit (DD, CG) + 120 implicit
    assert ProductLink(DEF, "PR_DIS_OWN") in gold.products
    assert len(gold.multi_product_clauses) == 19


def test_clause_text_is_available_for_extractors(gold) -> None:
    assert "occupation" in gold.clauses[DEF].lower()


def test_clause_keys_match_the_m10_format() -> None:
    assert clause_key("PW-DIS-OWN", 1, "PW-DIS-OWN-2.1") == DEF


# ---- precision, recall, F1 --------------------------------------------------------------------


def test_prf_counts() -> None:
    m = prf({"a", "b", "c"}, {"b", "c", "d", "e"})
    assert (m.tp, m.fp, m.fn) == (2, 1, 2)
    assert m.precision == pytest.approx(2 / 3) and m.recall == pytest.approx(0.5)
    assert m.f1 == pytest.approx(2 * (2 / 3) * 0.5 / (2 / 3 + 0.5))


def test_precision_is_undefined_when_nothing_is_predicted() -> None:
    m = prf(set(), {"a"})
    assert m.precision is None and m.recall == 0.0 and m.f1 is None


# ---- scoring ----------------------------------------------------------------------------------


def test_the_gold_scores_perfectly_against_itself(gold) -> None:
    s = score_extraction(Extraction(set(gold.concepts), set(gold.products), []), gold)
    assert s.concepts_strict.f1 == 1.0 and s.concepts_any_relation.f1 == 1.0
    assert s.products.f1 == 1.0 and s.products_multi.f1 == 1.0
    assert all(m.f1 == 1.0 for m in s.per_relation.values())


def test_nothing_extracted_recalls_nothing(gold) -> None:
    s = score_extraction(Extraction(set(), set(), []), gold)
    assert s.concepts_strict.recall == 0.0 and s.concepts_strict.precision is None


def test_the_wrong_relation_counts_only_in_the_any_relation_view(gold) -> None:
    pred = Extraction({ConceptLink(DEF, "OwnOccupation", "MENTIONS")}, set(), [])
    s = score_extraction(pred, gold)
    assert s.concepts_strict.tp == 0 and s.concepts_any_relation.tp == 1


def test_a_link_on_an_administrative_clause_is_a_flagged_false_positive(gold) -> None:
    admin = next(iter(sorted(gold.unannotated)))
    s = score_extraction(Extraction({ConceptLink(admin, "Claim", "MENTIONS")}, set(), []), gold)
    assert s.concepts_strict.fp == 1 and s.links_on_unannotated == 1


def test_a_concept_outside_the_vocabulary_is_counted(gold) -> None:
    pred = Extraction({ConceptLink(DEF, "proposed:Banana", "DEFINES")}, set(), [])
    assert score_extraction(pred, gold).out_of_vocabulary == ["proposed:Banana"]


def test_per_relation_and_per_concept_breakdowns(gold) -> None:
    pred = Extraction({ConceptLink(DEF, "OwnOccupation", "DEFINES")}, set(), [])
    s = score_extraction(pred, gold)
    assert s.per_relation["DEFINES"].tp == 1 and s.per_relation["EXCLUDES"].tp == 0
    assert s.per_concept["OwnOccupation"].tp == 1


def test_products_on_multi_product_documents_are_scored_separately(gold) -> None:
    # an implicit single-product link is right, but not part of the multi-product view
    s = score_extraction(Extraction(set(), {ProductLink(DEF, "PR_DIS_OWN")}, []), gold)
    assert s.products.tp == 1 and s.products_multi.tp == 0 and s.products_multi.precision is None


def test_review_items_are_counted_by_kind(gold) -> None:
    review = [
        ReviewItem(DEF, "other", "proposed:SomethingNew", "not in the vocabulary"),
        ReviewItem(
            DEF, "ambiguous", "occupation", "two candidates", ("OwnOccupation", "AnyOccupation")
        ),
    ]
    s = score_extraction(Extraction(set(), set(), review), gold)
    assert s.review_by_kind == {"other": 1, "ambiguous": 1, "low_confidence": 0}


# ---- report -----------------------------------------------------------------------------------


def test_report_shows_summary_breakdowns_and_errors(gold) -> None:
    from insuregraph.evaluation.extraction import render_extraction_report

    pred = Extraction(
        {ConceptLink(DEF, "OwnOccupation", "DEFINES"), ConceptLink(DEF, "Claim", "MENTIONS")},
        {ProductLink(DEF, "PR_DIS_OWN")}, [],
    )  # fmt: skip
    text = render_extraction_report(pred, gold, method="rules")
    assert "# Extraction Evaluation: rules" in text
    for heading in ("## Summary", "## By relation", "## By concept", "## Missed", "## Extra"):
        assert heading in text, heading
    assert "| OwnOccupation |" in text
    assert f"`{DEF}` Claim MENTIONS" in text  # an extra link is listed


def test_a_partial_run_is_scored_only_on_the_clauses_it_covered(gold) -> None:
    from insuregraph.evaluation.extraction import restrict

    part = restrict(gold, {DEF})
    assert set(part.clauses) == {DEF}
    assert all(lk.clause == DEF for lk in part.concepts | part.products)
    s = score_extraction(Extraction(set(part.concepts), set(part.products), []), part)
    assert s.concepts_strict.recall == 1.0
