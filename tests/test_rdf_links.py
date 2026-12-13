"""Tests for the M12 links as RDF and their SHACL shapes (Milestone 12d)."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest
import rdflib
from rdflib import RDF, Graph, Literal, Namespace, URIRef
from rdflib.namespace import SH

from insuregraph.corpus.validate import read_catalog
from insuregraph.domain.models import Policy, Product
from insuregraph.extraction.model import ConceptLink, Extraction, ProductLink
from insuregraph.extraction.resolve import resolve
from insuregraph.graph.concept_links import build_concept_rows
from insuregraph.graph.policy_links import PolicyFacts, governing_rows
from insuregraph.ingestion.gate import run_quality_gate
from insuregraph.ingestion.readers import read_records
from insuregraph.ontology.inventory import build_inventory, load_ontology
from insuregraph.ontology.mapping import load_mapping
from insuregraph.rdf.builder import BuildInfo, build_graph, individual
from insuregraph.rdf.links import DOC, build_links_graph, clause_iri, validate_links, version_iri
from insuregraph.validation.shacl import load_shapes

REPO = Path(__file__).resolve().parents[1]
RAW = REPO / "data" / "raw"
LINK_SHAPES = REPO / "shacl" / "insuregraph-link-shapes.ttl"
IG = Namespace("https://example.org/insuregraph/ontology#")
K = "PW-DIS-OWN@1#PW-DIS-OWN-2.1"


@pytest.fixture(scope="module")
def tbox() -> Graph:
    return load_ontology()


@pytest.fixture(scope="module")
def data(tbox) -> Graph:
    gate = run_quality_gate(REPO / "data")
    inv = build_inventory(tbox)
    mapping = load_mapping(REPO / "ontology" / "mapping" / "source_to_ontology.csv")
    return build_graph(gate.dataset, mapping, inv, BuildInfo("1.1.0", "1.2.0"))


@pytest.fixture(scope="module")
def entries():
    products = {p.product_id for p in read_records(RAW / "products.csv", Product)}
    return read_catalog(REPO / "corpus", products, [])


@pytest.fixture(scope="module")
def governing(entries):
    policies = [PolicyFacts(p.policy_id, p.product_id, p.issue_date)
                for p in read_records(RAW / "policies.csv", Policy)]  # fmt: skip
    return governing_rows(entries, policies)


@pytest.fixture(scope="module")
def concepts(tbox):
    inv = build_inventory(tbox)
    classes = {inv.local(c.iri): c.iri for c in inv.classes}
    both = Extraction(
        {ConceptLink(K, "OwnOccupation", "DEFINES"), ConceptLink(K, "Injury", "MENTIONS")},
        {ProductLink(K, "PR_DIS_OWN")}, [],
    )  # fmt: skip
    r = resolve({"llm": both, "rules": both}, classes, {"PR_DIS_OWN"})
    return build_concept_rows(r, inv, run_id="r1", methods=("llm", "rules"))


@pytest.fixture(scope="module")
def links(entries, governing, concepts) -> Graph:
    return build_links_graph(entries, governing, concepts)


def report_for(data, links, tbox):
    return validate_links(data, links, tbox, load_shapes(LINK_SHAPES))


# ---- the links graph ---------------------------------------------------------------------------


def test_the_links_graph_holds_versions_governance_and_clause_links(links) -> None:
    v1 = version_iri("PW-DIS-OWN@1")
    assert (v1, RDF.type, DOC.DocumentVersion) in links
    assert (v1, DOC.effectiveTo, Literal(date(2021, 12, 31), datatype=rdflib.XSD.date)) in links
    assert (individual("policies", "POL00333"), DOC.governedBy, v1) in links
    assert len(set(links.subject_objects(DOC.governedBy))) == 430
    c = clause_iri(K)
    assert str(c).endswith("clause/PW-DIS-OWN@1%23PW-DIS-OWN-2.1")  # '#' encoded
    assert (c, DOC.clauseKey, Literal(K)) in links
    assert (c, DOC.defines, IG.OwnOccupation) in links and (c, DOC.mentions, IG.Injury) in links
    assert (c, DOC.appliesTo, individual("products", "PR_DIS_OWN")) in links


def test_the_links_graph_adds_no_individuals_of_domain_classes(links) -> None:
    assert not any(str(o).startswith(str(IG)) for o in links.objects(None, RDF.type))


# ---- SHACL ---------------------------------------------------------------------------------------


def test_the_real_links_conform(data, links, tbox) -> None:
    report = report_for(data, links, tbox)
    assert report.conforms, report.violations[:3]
    assert report.results == ()


def test_a_policy_with_two_wordings_is_a_violation(data, links, tbox) -> None:
    bad = Graph() + links
    bad.add((individual("policies", "POL00333"), DOC.governedBy, version_iri("PW-DIS-OWN@2")))
    hits = {(r.focus_node, r.component) for r in report_for(data, bad, tbox).violations}
    assert ("policy:POL00333", "MaxCountConstraintComponent") in hits


def test_a_policy_without_a_wording_is_a_violation(data, links, tbox) -> None:
    bad = Graph() + links
    bad.remove((individual("policies", "POL00333"), DOC.governedBy, None))
    hits = {(r.focus_node, r.component) for r in report_for(data, bad, tbox).violations}
    assert ("policy:POL00333", "MinCountConstraintComponent") in hits


def test_a_wording_not_in_force_at_issue_is_a_violation(data, links, tbox) -> None:
    bad = Graph() + links  # POL00333 was issued before 2022: v2 was not yet in force
    bad.remove((individual("policies", "POL00333"), DOC.governedBy, None))
    bad.add((individual("policies", "POL00333"), DOC.governedBy, version_iri("PW-DIS-OWN@2")))
    hits = {(r.focus_node, r.component) for r in report_for(data, bad, tbox).violations}
    assert ("policy:POL00333", "SPARQLConstraintComponent") in hits


def test_a_link_to_something_that_is_not_a_domain_class_is_a_violation(data, links, tbox) -> None:
    bad = Graph() + links
    bad.add((clause_iri(K), DOC.mentions, individual("products", "PR_DIS_OWN")))
    messages = [r.message for r in report_for(data, bad, tbox).violations]
    assert any("domain ontology" in m for m in messages)


# ---- the shapes themselves -----------------------------------------------------------------------


def test_link_shapes_only_use_terms_from_the_ontology(tbox) -> None:
    shapes = load_shapes(LINK_SHAPES)
    declared = {s for s in tbox.subjects(RDF.type, None) if isinstance(s, URIRef)}
    for term in [*shapes.objects(None, SH.path), *shapes.objects(None, SH.targetClass),
                 *shapes.objects(None, SH["class"])]:  # fmt: skip
        assert term in declared, term
    prefixes = {"ig": str(IG), "doc": str(DOC)}
    for query in shapes.objects(None, SH.select):
        for prefix, local in re.findall(r"\b(ig|doc):(\w+)", str(query)):
            assert URIRef(prefixes[prefix] + local) in declared, f"{prefix}:{local}"
