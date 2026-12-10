"""Tests for the RDF data graph (Milestone 3b).

Most assertions compare the graph with the validated source records, so they check the
mapping's *behaviour*, not just hard-coded numbers.
"""

from __future__ import annotations

import dataclasses
from datetime import date
from decimal import Decimal
from pathlib import Path

import owlrl
import pytest
import rdflib
from rdflib import OWL, RDF, Graph, Literal, Namespace, URIRef
from rdflib.compare import isomorphic
from rdflib.namespace import DCTERMS, PROV

from insuregraph.cli import EXIT_DATA_INVALID, EXIT_OK, main
from insuregraph.ingestion.gate import run_quality_gate
from insuregraph.ontology.inventory import build_inventory, load_ontology
from insuregraph.ontology.mapping import load_mapping
from insuregraph.profiling import FOREIGN_KEYS
from insuregraph.rdf.builder import (
    SEGMENTS,
    BuildInfo,
    RdfBuildError,
    build_graph,
    individual,
    source_iri,
    to_literal,
)
from insuregraph.rdf.report import render_report, serialize

REPO = Path(__file__).resolve().parents[1]
DATA_DIR = REPO / "data"
NEGATIVE = REPO / "tests" / "fixtures" / "negative" / "v1.0.0_rule_violations"
OWL_FILE = REPO / "ontology" / "insuregraph.owl"
MAPPING = REPO / "ontology" / "mapping" / "source_to_ontology.csv"
REPORT = REPO / "reports" / "rdf_build_summary.md"
IG = Namespace("https://example.org/insuregraph/ontology#")
INFO = BuildInfo(dataset_version="1.1.0", ontology_version="1.1.0")


@pytest.fixture(scope="module")
def tbox() -> Graph:
    return load_ontology(OWL_FILE)


@pytest.fixture(scope="module")
def inv(tbox):
    return build_inventory(tbox)


@pytest.fixture(scope="module")
def rows():
    return load_mapping(MAPPING)


@pytest.fixture(scope="module")
def dataset():
    gate = run_quality_gate(DATA_DIR)
    assert gate.passed and gate.dataset is not None
    return gate.dataset


@pytest.fixture(scope="module")
def g(dataset, rows, inv) -> Graph:
    return build_graph(dataset, rows, inv, INFO)


# ---- shape of the graph -------------------------------------------------------------------


def test_one_individual_per_record(g: Graph, dataset, rows) -> None:
    classes = {r.source_table: r.ontology_term for r in rows if r.source_column == "*"}
    for table, n in dataset.counts().items():
        assert len(set(g.subjects(RDF.type, IG[classes[table]]))) == n, table
    assert len(g) == 15688  # arithmetic in docs/RDF_MODEL.md


def test_iri_pattern(dataset) -> None:
    assert individual("policies", "POL00001") == URIRef(
        "https://example.org/insuregraph/data/policy/POL00001"
    )
    with pytest.raises(RdfBuildError, match="not IRI-safe"):
        individual("customers", "CUST 0001")


def test_product_type_selects_subclass(g: Graph, dataset) -> None:
    expected = {
        "LIFE": IG.LifeInsuranceProduct,
        "CRITICAL_ILLNESS": IG.CriticalIllnessProduct,
        "DISABILITY": IG.DisabilityInsuranceProduct,
    }
    for p in dataset.products:
        s = individual("products", p.product_id)
        assert {IG.InsuranceProduct, expected[p.product_type.value]} <= set(g.objects(s, RDF.type))


# ---- datatypes ------------------------------------------------------------------------------


def test_every_datatype_property_has_the_mapped_datatype(g: Graph, rows, dataset) -> None:
    for r in rows:
        if r.target_kind != "datatype_property" or r.status != "mapped":
            continue
        objects = list(g.objects(None, IG[r.ontology_term]))
        assert objects, r.ontology_term
        want = None if r.xsd_datatype == "xsd:string" else rdflib.XSD[r.xsd_datatype.split(":")[1]]
        assert all(isinstance(o, Literal) and o.datatype == want for o in objects), r
    # currency is shared: one value per policy and per claim
    assert len(list(g.triples((None, IG.currency, None)))) == len(dataset.policies) + len(
        dataset.claims
    )


def test_values_survive_exactly(g: Graph, dataset) -> None:
    pol = dataset.policies[0]
    s = individual("policies", pol.policy_id)
    assert g.value(s, IG.issueDate).toPython() == pol.issue_date
    assert g.value(s, IG.faceAmount).toPython() == pol.face_amount  # Decimal, not float
    assert str(g.value(s, IG.faceAmount)) == str(pol.face_amount)  # lexical form kept
    cust = dataset.customers[0]
    c = individual("customers", cust.customer_id)
    assert g.value(c, IG.consentMarketing).toPython() is cust.consent_marketing
    assert str(g.value(c, IG.customerId)) == cust.customer_id  # ID stays a string


@pytest.mark.parametrize(
    ("value", "xsd", "message"),
    [
        ("2020-01-01", "xsd:date", "expected date"),
        (1.5, "xsd:decimal", "expected Decimal"),  # binary float is never money
        (True, "xsd:integer", "expected int"),  # bool is an int in Python
        (Decimal("5"), "xsd:string", "expected text"),
        (date(2020, 1, 1), "xsd:dateTime", "unsupported"),
    ],
)
def test_to_literal_never_coerces(value, xsd, message) -> None:
    with pytest.raises(RdfBuildError, match=message):
        to_literal(value, xsd, "t.c [X]")


# ---- links ----------------------------------------------------------------------------------


def test_every_edge_matches_its_foreign_key(g: Graph, rows, dataset) -> None:
    fk_parent = {(child, col): parent for child, col, parent, _ in FOREIGN_KEYS}
    for r in rows:
        if r.target_kind != "object_property":
            continue
        parent = fk_parent[(r.source_table, r.source_column)]
        expected = {
            (individual(r.source_table, rec.key), individual(parent, getattr(rec, r.source_column)))
            for rec in getattr(dataset, r.source_table)
        }
        assert set(g.subject_objects(IG[r.ontology_term])) == expected, r.ontology_term


def test_no_dangling_links(g: Graph, inv) -> None:
    for p in (p for p in inv.properties if p.kind == "object"):
        for o in g.objects(None, URIRef(p.iri)):
            assert (o, RDF.type, None) in g, f"{p.iri} -> {o} has no type"


def test_dangling_reference_is_refused(dataset, rows, inv) -> None:
    broken = dataclasses.replace(dataset, products=dataset.products[1:])
    with pytest.raises(RdfBuildError, match="not found in products"):
        build_graph(broken, rows, inv, INFO)


def test_only_asserted_facts(g: Graph, dataset) -> None:
    """Roles and inverse edges are the reasoner's job (D1); contact data is excluded (D6)."""
    for inferred in (IG.Policyholder, IG.Insured, IG.PolicyParty):
        assert (None, RDF.type, inferred) not in g
    for inverse in (IG.owns, IG.insuredUnder, IG.hasClaim, IG.designates, IG.hasPolicy):
        assert (None, inverse, None) not in g
    literals = {str(o) for o in g.objects() if isinstance(o, Literal)}
    assert not any(c.email in literals or c.phone in literals for c in dataset.customers)


def test_gap_columns_are_refused(dataset, rows, inv) -> None:
    gapped = tuple(
        dataclasses.replace(r, status="gap", ontology_term="notInOntology")
        if (r.source_table, r.source_column) == ("customers", "city")
        else r
        for r in rows
    )
    with pytest.raises(RdfBuildError, match="customers.city"):
        build_graph(dataset, gapped, inv, INFO)


# ---- provenance -------------------------------------------------------------------------------


def test_every_record_is_traceable_to_its_source_file(g: Graph, dataset) -> None:
    for table in SEGMENTS:
        src = source_iri("1.1.0", table)
        derived = set(g.subjects(PROV.wasDerivedFrom, src))
        assert derived == {individual(table, r.key) for r in getattr(dataset, table)}
        dataset_node = g.value(src, DCTERMS.isPartOf)
        assert g.value(dataset_node, DCTERMS.hasVersion) == Literal("1.1.0")


# ---- serialisation ----------------------------------------------------------------------------


def test_turtle_round_trips(g: Graph) -> None:
    assert isomorphic(Graph().parse(data=serialize(g), format="turtle"), g)


def test_committed_report_is_current(g: Graph) -> None:
    """The report holds the SHA-256 of the Turtle written by another process: determinism."""
    expected = render_report(g, serialize(g), "1.1.0", "1.1.0")
    assert REPORT.read_text(encoding="utf-8") == expected


# ---- with the ontology: what a reasoner adds ----------------------------------------------------


def test_reasoner_infers_roles_and_finds_no_contradiction(g: Graph, tbox: Graph, dataset) -> None:
    closure = Graph()
    closure += tbox
    closure += g
    owlrl.DeductiveClosure(owlrl.OWLRL_Semantics).expand(closure)
    holders = {individual("customers", p.policyholder_customer_id) for p in dataset.policies}
    insured = {individual("customers", p.insured_customer_id) for p in dataset.policies}
    assert set(closure.subjects(RDF.type, IG.Policyholder)) == holders
    assert set(closure.subjects(RDF.type, IG.Insured)) == insured
    assert (None, RDF.type, OWL.Nothing) not in closure
    # Inverse edges appear only after reasoning
    claim = dataset.claims[0]
    assert (
        individual("policies", claim.policy_id),
        IG.hasClaim,
        individual("claims", claim.claim_id),
    ) in closure


# ---- CLI --------------------------------------------------------------------------------------


def test_cli_rdf_build(tmp_path: Path, capsys) -> None:
    env = ["--env-file", str(tmp_path / "none.env"), "--log-level", "WARNING"]
    out, report = tmp_path / "data.ttl", tmp_path / "summary.md"
    args = ["rdf", "build", "--out", str(out), "--report", str(report)]
    assert main([*env, *args, "--data-dir", str(DATA_DIR)]) == EXIT_OK
    assert "Built 15688 triples (dataset 1.1.0, ontology 1.1.0)" in capsys.readouterr().out
    assert report.read_text(encoding="utf-8") == REPORT.read_text(encoding="utf-8")
    assert len(Graph().parse(out, format="turtle")) == 15688


def test_cli_rdf_build_refuses_data_that_fails_the_gate(tmp_path: Path, capsys) -> None:
    env = ["--env-file", str(tmp_path / "none.env"), "--log-level", "WARNING"]
    out = tmp_path / "data.ttl"
    report = tmp_path / "summary.md"
    code = main([*env, "rdf", "build", "--data-dir", str(NEGATIVE), "--out", str(out),
                 "--report", str(report)])  # fmt: skip
    assert code == EXIT_DATA_INVALID and not out.exists() and not report.exists()
    assert "Not built" in capsys.readouterr().out
