"""Tests for the rules extractor (Milestone 11, step 2: approach B)."""

from __future__ import annotations

from pathlib import Path

from insuregraph.evaluation.extraction import load_gold
from insuregraph.extraction.clauses import ClauseRecord, load_clauses
from insuregraph.extraction.model import ConceptLink, ProductLink
from insuregraph.extraction.rules import concept_terms, extract_rules, find_terms, normalise

REPO = Path(__file__).resolve().parents[1]
VOCAB = frozenset({
    "Claim", "OwnOccupation", "Insured", "Policyholder", "proposed:PreExistingCondition",
    "proposed:SurvivalPeriod", "proposed:Sickness", "proposed:Injury", "proposed:WarRisk",
    "proposed:HazardousActivity",
})  # fmt: skip
NAMES = {
    "PR_CI_PLUS": "Critical Illness Plus", "PR_TERM20": "Term Life 20",
    "PR_DIS_OWN": "Disability Own Occupation", "PR_DIS_ANY": "Disability Any Occupation",
}  # fmt: skip


def clause(section: str, title: str, body: str, products=("PR_CI_PLUS",), key="X@1#X-1.1"):
    return ClauseRecord(key=key, doc_type="policy_wording", products=tuple(products),
                        section_title=section, title=title, body=body)  # fmt: skip


def links(extraction) -> set[tuple[str, str]]:
    return {(lk.concept, lk.relation) for lk in extraction.concepts}


# ---- terms and matching ------------------------------------------------------------------------


def test_terms_come_from_the_concept_name_and_synonyms() -> None:
    terms = concept_terms(VOCAB)
    assert "pre existing condition" in terms["proposed:PreExistingCondition"]
    assert "pre existing" in terms["proposed:PreExistingCondition"]  # a hand-written synonym
    assert "own occupation" in terms["OwnOccupation"]
    assert "insured person" in terms["Insured"]


def test_matching_ignores_hyphens_case_and_plurals() -> None:
    assert normalise("Own-Occupation") == "own occupation"
    terms = concept_terms(VOCAB)
    assert "proposed:HazardousActivity" in find_terms("Hazardous activities are excluded", terms)
    assert "OwnOccupation" in find_terms("under an own-occupation definition", terms)


def test_matching_respects_word_boundaries() -> None:
    terms = concept_terms(VOCAB)
    assert "proposed:WarRisk" not in find_terms("an award paid towards the claim", terms)
    assert "proposed:WarRisk" in find_terms("caused by war or terrorism", terms)


# ---- relations ----------------------------------------------------------------------------------


def test_a_titled_concept_in_the_exclusions_section_is_excluded() -> None:
    e = extract_rules([clause("What we do not cover", "Pre-existing conditions",
                              "We do not pay for an illness related to an earlier condition.")],
                      VOCAB, NAMES)  # fmt: skip
    assert ("proposed:PreExistingCondition", "EXCLUDES") in links(e)


def test_a_titled_concept_in_the_definitions_section_is_defined() -> None:
    c = clause("Definitions", "Survival period", "The insured person must survive.")
    e = extract_rules([c], VOCAB, NAMES)
    assert ("proposed:SurvivalPeriod", "DEFINES") in links(e)
    assert ("Insured", "MENTIONS") in links(e)  # body only


def test_means_defines_outside_a_definitions_section() -> None:
    e = extract_rules([clause("Glossary", "Sickness and injury",
                              "Sickness means an illness. Injury means bodily injury.")],
                      VOCAB, NAMES)  # fmt: skip
    assert {("proposed:Sickness", "DEFINES"), ("proposed:Injury", "DEFINES")} <= links(e)


def test_a_concept_only_in_the_body_is_mentioned() -> None:
    c = clause("Making a claim", "Notice", "Tell us about the claim within 90 days.")
    e = extract_rules([c], VOCAB, NAMES)
    assert links(e) == {("Claim", "MENTIONS")}


def test_rules_only_ever_produce_vocabulary_concepts_and_never_guess() -> None:
    gold = load_gold(REPO / "corpus")
    e = extract_rules(load_clauses(REPO / "corpus"), gold.vocabulary, NAMES)
    assert {lk.concept for lk in e.concepts} <= gold.vocabulary
    assert e.review == []


# ---- products -----------------------------------------------------------------------------------


def test_a_single_product_document_links_its_product() -> None:
    e = extract_rules([clause("Definitions", "Survival period", "…")], VOCAB, NAMES)
    assert e.products == {ProductLink("X@1#X-1.1", "PR_CI_PLUS")}


def test_a_shared_document_links_the_products_it_names() -> None:
    c = clause("Evidence", "Evidence of diagnosis", "For Critical Illness Plus, send the report.",
               products=("PR_TERM20", "PR_CI_PLUS", "PR_DIS_OWN"))  # fmt: skip
    assert extract_rules([c], VOCAB, NAMES).products == {ProductLink("X@1#X-1.1", "PR_CI_PLUS")}


def test_a_shared_clause_naming_no_product_applies_to_all_of_them() -> None:
    c = clause("How to claim", "How to claim", "Claims are made by phone.",
               products=("PR_TERM20", "PR_CI_PLUS"))  # fmt: skip
    assert {lk.product_id for lk in extract_rules([c], VOCAB, NAMES).products} == {
        "PR_TERM20", "PR_CI_PLUS",
    }  # fmt: skip


def test_load_clauses_has_every_clause_with_titles() -> None:
    records = load_clauses(REPO / "corpus")
    assert len(records) == 139
    r = next(r for r in records if r.key == "PW-CI-PLUS@2#PW-CI-PLUS-5.2")
    assert r.section_title == "What we do not cover" and r.title == "Pre-existing conditions"
    assert not r.body.startswith("5.2")  # the "5.2 Title." lead is removed


def test_concept_link_shape() -> None:
    e = extract_rules([clause("Definitions", "Survival period", "…")], VOCAB, NAMES)
    assert ConceptLink("X@1#X-1.1", "proposed:SurvivalPeriod", "DEFINES") in e.concepts
