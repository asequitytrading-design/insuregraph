"""Tests for clause → concept and clause → product links in Neo4j (Milestone 12c)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from insuregraph.extraction.model import ConceptLink, Extraction, ProductLink
from insuregraph.extraction.resolve import resolve
from insuregraph.graph.concept_links import (
    CONCEPT_LABELS,
    CONCEPT_RELATIONSHIPS,
    ConceptRows,
    build_concept_rows,
    link_concepts,
    run_id_for,
    traversal_expected,
    verification_queries,
)
from insuregraph.graph.loader import LoadError, LoadRefused
from insuregraph.ontology.inventory import build_inventory, load_ontology

NS = "https://example.org/insuregraph/ontology#"
K1, K2 = "PW-X@1#PW-X-2.1", "PW-X@1#PW-X-3.1"


@pytest.fixture(scope="module")
def inv():
    return build_inventory(load_ontology())


def classes(inv) -> dict[str, str]:
    return {inv.local(c.iri): c.iri for c in inv.classes}


def resolution(inv):
    both = Extraction(
        {ConceptLink(K1, "OwnOccupation", "DEFINES"), ConceptLink(K2, "Suicide", "EXCLUDES")},
        {ProductLink(K1, "PR_DIS_OWN")}, [],
    )  # fmt: skip
    return resolve({"llm": both, "rules": both}, classes(inv), {"PR_DIS_OWN"})


def test_concepts_are_the_domain_classes_with_their_hierarchy(inv) -> None:
    rows = build_concept_rows(resolution(inv), inv, run_id="r1", methods=("llm", "rules"))
    names = {r["props"]["name"] for r in rows.concepts}
    assert len(rows.concepts) == 56 and {"OwnOccupation", "WaitingPeriod", "Hazard"} <= names
    assert not any("/doc#" in r["key"] or "prov#" in r["key"] for r in rows.concepts)
    assert {"start": NS + "Suicide", "end": NS + "Hazard"} in [
        {"start": r["start"], "end": r["end"]} for r in rows.subclass_of
    ]


def test_links_carry_the_relation_type_and_provenance(inv) -> None:
    rows = build_concept_rows(resolution(inv), inv, run_id="r1", methods=("llm", "rules"))
    assert [r["end"] for r in rows.links["DEFINES"]] == [NS + "OwnOccupation"]
    assert [r["end"] for r in rows.links["EXCLUDES"]] == [NS + "Suicide"]
    assert rows.links["MENTIONS"] == []
    props = rows.links["DEFINES"][0]["props"]
    assert props == {"run_id": "r1", "methods": ["llm", "rules"], "confidence": 1.0,
                     "derived_from": "resolution"}  # fmt: skip
    assert rows.products == [{"start": K1, "end": "PR_DIS_OWN", "props": props}]


def test_review_items_never_become_links(inv) -> None:
    llm = Extraction({ConceptLink(K1, "OwnOccupation", "DEFINES")}, set(), [])
    rules = Extraction({ConceptLink(K1, "OwnOccupation", "MENTIONS")}, set(), [])
    r = resolve({"llm": llm, "rules": rules}, classes(inv), set())
    rows = build_concept_rows(r, inv, run_id="r1", methods=("llm", "rules"))
    assert sum(len(v) for v in rows.links.values()) == 0  # ambiguous → review only


def test_a_link_without_an_iri_is_refused(inv) -> None:
    both = Extraction({ConceptLink(K1, "proposed:Brandnew", "MENTIONS")}, set(), [])
    r = resolve({"llm": both, "rules": both}, classes(inv), set())
    assert r.concepts[0].iri is None
    with pytest.raises(LoadRefused, match="no IRI"):
        build_concept_rows(r, inv, run_id="r1", methods=("llm", "rules"))


def test_the_run_id_is_a_hash_of_the_inputs() -> None:
    a = run_id_for({"llm": b"x", "rules": b"y"})
    assert a == run_id_for({"rules": b"y", "llm": b"x"}) and len(a) == 16
    assert a != run_id_for({"llm": b"x", "rules": b"z"})


def test_the_traversal_expectation_counts_links_on_the_governing_version(inv) -> None:
    rows = build_concept_rows(resolution(inv), inv, run_id="r1", methods=("llm", "rules"))
    assert traversal_expected(rows, [("POL1", "PW-X@1"), ("POL2", "PW-Y@1")]) == {
        "POL1": 2, "POL2": 0,
    }  # fmt: skip


# ---- loading (fake driver) ---------------------------------------------------------------------


class FakeDriver:
    def __init__(self, missing_in: str | None = None) -> None:
        self.queries: list[str] = []
        self.missing_in = missing_in

    def execute_query(self, query: str, **kwargs: Any):
        self.queries.append(query)
        rows = kwargs.get("rows", [])
        n = len(rows) - (1 if self.missing_in and self.missing_in in query and rows else 0)
        counters = SimpleNamespace(nodes_created=0, relationships_created=n,
                                   relationships_deleted=0, constraints_added=0,
                                   nodes_deleted=0)  # fmt: skip
        return [{"n": n}], SimpleNamespace(counters=counters), None


def test_load_order_constraints_concepts_run_stale_cleanup_then_links(inv) -> None:
    rows = build_concept_rows(resolution(inv), inv, run_id="r1", methods=("llm", "rules"))
    driver = FakeDriver()
    link_concepts(driver, "insuregraph", rows)
    joined = "\n".join(driver.queries)
    order = [joined.index(s) for s in ("CREATE CONSTRAINT", "MERGE (n:Concept",
                                       ":SUBCLASS_OF", "MERGE (x:ExtractionRun",
                                       "DELETE r", "[r:DEFINES]")]  # fmt: skip
    assert order == sorted(order)


def test_a_missing_clause_stops_the_load_with_a_hint(inv) -> None:
    rows = build_concept_rows(resolution(inv), inv, run_id="r1", methods=("llm", "rules"))
    with pytest.raises(LoadError, match="load-docs"):
        link_concepts(FakeDriver(missing_in="[r:DEFINES]"), "insuregraph", rows)


def test_verification_names(inv) -> None:
    q = verification_queries()
    for name in ("nodes:Concept", "relationships:SUBCLASS_OF", "links:DEFINES", "links:EXCLUDES",
                 "links:MENTIONS", "clause_applies_to", "links_from_other_runs",
                 "extraction_runs"):  # fmt: skip
        assert name in q, name


def test_the_guard_knows_the_new_labels_and_types() -> None:
    assert set(CONCEPT_LABELS) == {"Concept", "ExtractionRun"}
    assert set(CONCEPT_RELATIONSHIPS) == {"DEFINES", "EXCLUDES", "MENTIONS", "SUBCLASS_OF"}
    assert isinstance(ConceptRows(), ConceptRows)
