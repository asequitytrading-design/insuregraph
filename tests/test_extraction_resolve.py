"""Tests for resolution (Milestone 11, step 4): links → IRIs, with confidence and review."""

from __future__ import annotations

import json
from pathlib import Path

from insuregraph.extraction.model import ConceptLink, Extraction, ProductLink, ReviewItem
from insuregraph.extraction.resolve import resolve, review_yield, save_resolution

NS = "https://example.org/insuregraph/ontology#"
CLASSES = {"Claim": NS + "Claim", "OwnOccupation": NS + "OwnOccupation"}
PRODUCTS = {"PR_TERM20", "PR_CI_PLUS"}
K = "X@1#X-1.1"


def ex(concepts=(), products=(), review=()) -> Extraction:
    return Extraction({ConceptLink(K, c, r) for c, r in concepts},
                      {ProductLink(K, p) for p in products}, list(review))  # fmt: skip


def test_links_both_methods_agree_on_are_accepted_with_an_ontology_iri() -> None:
    r = resolve({"llm": ex([("Claim", "MENTIONS")]), "rules": ex([("Claim", "MENTIONS")])},
                CLASSES, PRODUCTS)  # fmt: skip
    (c,) = r.concepts
    assert (c.concept, c.relation, c.iri, c.status) == (
        "Claim",
        "MENTIONS",
        NS + "Claim",
        "ontology",
    )
    assert c.confidence == 1.0 and c.sources == ("llm", "rules")
    assert r.review == []


def test_a_proposed_concept_gets_no_invented_iri() -> None:
    both = ex([("proposed:WaitingPeriod", "DEFINES")])
    (c,) = resolve({"llm": both, "rules": both}, CLASSES, PRODUCTS).concepts
    assert c.iri is None and c.status == "proposed"


def test_a_relation_disagreement_is_ambiguous_and_not_accepted() -> None:
    r = resolve({"llm": ex([("Claim", "DEFINES")]), "rules": ex([("Claim", "MENTIONS")])},
                CLASSES, PRODUCTS)  # fmt: skip
    assert r.concepts == []
    (item,) = r.review
    assert (item.kind, item.value, item.candidates) == (
        "ambiguous",
        "Claim",
        ("DEFINES", "MENTIONS"),
    )
    assert "llm DEFINES" in item.reason and "rules MENTIONS" in item.reason
    assert item.confidence == 0.5


def test_a_link_only_one_method_found_is_low_confidence() -> None:
    r = resolve({"llm": ex([("Claim", "MENTIONS")]), "rules": ex()}, CLASSES, PRODUCTS)
    assert r.concepts == []
    (item,) = r.review
    assert (item.kind, item.value, item.candidates) == ("low_confidence", "Claim", ("MENTIONS",))
    assert item.confidence == 0.5 and "only llm" in item.reason


def test_a_concept_that_is_neither_proposed_nor_in_the_ontology_is_reviewed() -> None:
    both = ex([("Banana", "MENTIONS")])
    r = resolve({"llm": both, "rules": both}, CLASSES, PRODUCTS)
    assert r.concepts == [] and r.review[0].kind == "other" and r.review[0].value == "Banana"


def test_one_extraction_alone_is_accepted_in_full() -> None:
    r = resolve({"llm": ex([("Claim", "MENTIONS")], ["PR_TERM20"])}, CLASSES, PRODUCTS)
    assert len(r.concepts) == 1 and len(r.products) == 1 and r.review == []


def test_products_resolve_to_graph_nodes_and_disagreements_are_reviewed() -> None:
    llm, rules = ex(products=["PR_TERM20", "PR_CI_PLUS"]), ex(products=["PR_TERM20"])
    r = resolve({"llm": llm, "rules": rules}, CLASSES, PRODUCTS)
    (p,) = r.products
    assert p.product_id == "PR_TERM20"
    assert p.iri == "https://example.org/insuregraph/data/product/PR_TERM20"
    (item,) = r.review
    assert (item.kind, item.value) == ("low_confidence", "PR_CI_PLUS")


def test_an_unknown_product_is_reviewed_not_linked() -> None:
    both = ex(products=["PR_NOPE"])
    r = resolve({"llm": both, "rules": both}, CLASSES, PRODUCTS)
    assert r.products == [] and r.review[0].kind == "other"


def test_review_items_from_the_extractors_are_carried_over() -> None:
    other = ReviewItem(K, "other", "DeferredPeriod", "DEFINES: not listed")
    r = resolve({"llm": ex(review=[other]), "rules": ex()}, CLASSES, PRODUCTS)
    assert other in r.review


def test_review_yield_counts_how_often_the_reviewer_would_find_the_gold_answer() -> None:
    review = [
        ReviewItem(K, "ambiguous", "Claim", "", ("DEFINES", "MENTIONS"), 0.5),
        ReviewItem(K, "ambiguous", "OwnOccupation", "", ("DEFINES", "MENTIONS"), 0.5),
        ReviewItem(K, "low_confidence", "proposed:Bonus", "", ("MENTIONS",), 0.5),
    ]
    gold = {ConceptLink(K, "Claim", "MENTIONS")}
    y = review_yield(review, gold)
    assert y["ambiguous"] == {"items": 2, "concept_in_gold": 1, "gold_relation_offered": 1}
    assert y["low_confidence"] == {"items": 1, "concept_in_gold": 0, "gold_relation_offered": 0}


def test_a_resolution_is_saved_as_json(tmp_path: Path) -> None:
    both = ex([("Claim", "MENTIONS")], ["PR_TERM20"])
    path = tmp_path / "resolved.json"
    save_resolution(resolve({"llm": both, "rules": both}, CLASSES, PRODUCTS), path)
    data = json.loads(path.read_text())
    assert data["concepts"][0]["iri"] == NS + "Claim"
    assert data["products"][0]["product_id"] == "PR_TERM20"
    assert data["review"] == []


def test_the_resolution_report_shows_accepted_scores_review_and_yield() -> None:
    from insuregraph.evaluation.extraction import load_gold, render_resolution_report

    gold = load_gold(Path(__file__).resolve().parents[1] / "corpus")
    k = "PW-DIS-OWN@1#PW-DIS-OWN-2.1"
    llm = Extraction(
        {ConceptLink(k, "OwnOccupation", "DEFINES")}, {ProductLink(k, "PR_TERM20")}, []
    )
    rules = Extraction({ConceptLink(k, "OwnOccupation", "MENTIONS")}, set(), [])
    r = resolve({"llm": llm, "rules": rules}, CLASSES, PRODUCTS)
    text = render_resolution_report(r, gold, methods=("llm", "rules"))
    assert "# Extraction Resolution: llm + rules" in text
    for heading in ("## Accepted links", "## Review list", "## Review yield", "## Resolved IRIs"):
        assert heading in text, heading
    assert "ambiguous" in text and "OwnOccupation" in text


def test_review_is_ranked_ambiguous_first_then_low_confidence_grouped_by_concept() -> None:
    from insuregraph.extraction.resolve import rank_review

    def item(kind, value, clause="A@1#A-1"):
        return ReviewItem(clause, kind, value, "", (), 0.5)

    review = [
        item("low_confidence", "Claim", "A@1#A-2"), item("other", "Banana"),
        item("low_confidence", "Insured", "A@1#A-1"), item("ambiguous", "Claim"),
        item("low_confidence", "Insured", "A@1#A-3"), item("low_confidence", "Claim", "A@1#A-1"),
        item("low_confidence", "Insured", "A@1#A-2"),
    ]  # fmt: skip
    ranked = [(r.kind, r.value, r.clause[-1]) for r in rank_review(review)]
    assert ranked == [
        ("ambiguous", "Claim", "1"),
        ("low_confidence", "Insured", "1"), ("low_confidence", "Insured", "2"),
        ("low_confidence", "Insured", "3"),  # the biggest group first: dismissed in one pass
        ("low_confidence", "Claim", "1"), ("low_confidence", "Claim", "2"),
        ("other", "Banana", "1"),
    ]  # fmt: skip
    assert sorted(rank_review(review), key=id) == sorted(review, key=id)  # nothing dropped


def test_the_report_groups_low_confidence_items_by_concept() -> None:
    from insuregraph.evaluation.extraction import load_gold, render_resolution_report

    gold = load_gold(Path(__file__).resolve().parents[1] / "corpus")
    llm = Extraction({ConceptLink(f"A@1#A-{i}", "Claim", "MENTIONS") for i in range(3)}, set(), [])
    r = resolve({"llm": llm, "rules": ex()}, CLASSES, PRODUCTS)
    text = render_resolution_report(r, gold, methods=("llm", "rules"))
    assert "### Low-confidence items by concept" in text
    assert "| Claim | 3 | only llm 3 |" in text


def test_a_proposed_name_resolves_to_the_class_once_the_ontology_has_it() -> None:
    """Extractions saved before ontology 1.2.0 say "proposed:X"; after the extension, X is real."""
    classes = {**CLASSES, "WaitingPeriod": NS + "WaitingPeriod"}
    both = ex([("proposed:WaitingPeriod", "DEFINES")])
    (c,) = resolve({"llm": both, "rules": both}, classes, PRODUCTS).concepts
    assert (c.concept, c.iri, c.status) == ("WaitingPeriod", NS + "WaitingPeriod", "ontology")


def test_old_and_new_names_for_the_same_concept_agree() -> None:
    classes = {**CLASSES, "WaitingPeriod": NS + "WaitingPeriod"}
    llm, rules = ex([("WaitingPeriod", "DEFINES")]), ex([("proposed:WaitingPeriod", "DEFINES")])
    r = resolve({"llm": llm, "rules": rules}, classes, PRODUCTS)
    assert [c.concept for c in r.concepts] == ["WaitingPeriod"] and r.review == []
