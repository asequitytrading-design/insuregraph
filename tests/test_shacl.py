"""Tests for SHACL validation (Milestone 4).

The expected results are exact: each invalid fixture policy has one known defect, and the test
asserts the full set of (severity, focus node, path, constraint component) — no more, no less.
"""

from __future__ import annotations

from pathlib import Path

import owlrl
import pytest
from pyshacl import validate
from rdflib import OWL, RDF, BNode, Graph, Namespace, URIRef
from rdflib.namespace import SH

from insuregraph.cli import EXIT_DATA_INVALID, EXIT_OK, main
from insuregraph.ingestion.gate import run_quality_gate
from insuregraph.ontology.inventory import build_inventory, load_ontology
from insuregraph.ontology.mapping import load_mapping
from insuregraph.rdf.builder import BuildInfo, build_graph
from insuregraph.validation.shacl import load_shapes, validate_graph

REPO = Path(__file__).resolve().parents[1]
SHAPES = REPO / "shacl" / "insuregraph-shapes.ttl"
FIXTURES = REPO / "shacl" / "fixtures"
VALID = FIXTURES / "policy_valid.ttl"
INVALID = FIXTURES / "policy_invalid.ttl"
OWL_FILE = REPO / "ontology" / "insuregraph.owl"
IG = Namespace("https://example.org/insuregraph/ontology#")
POLICY = Namespace("https://example.org/insuregraph/data/policy/")
PRODUCT = Namespace("https://example.org/insuregraph/data/product/")

EXPECTED_INVALID = {
    ("Violation", "policy:POL90101", "ig:policyId", "MinCountConstraintComponent"),
    ("Violation", "policy:POL90102", "ig:policyId", "PatternConstraintComponent"),
    ("Violation", "policy:POL90103", "ig:policyStatus", "MaxCountConstraintComponent"),
    ("Violation", "policy:POL90104", "ig:policyStatus", "InConstraintComponent"),
    ("Violation", "policy:POL90105", "ig:issueDate", "DatatypeConstraintComponent"),
    ("Violation", "policy:POL90105", "ig:issueDate", "MaxInclusiveConstraintComponent"),
    ("Violation", "policy:POL90106", "ig:issueDate", "MaxInclusiveConstraintComponent"),
    ("Violation", "policy:POL90107", "ig:faceAmount", "MinInclusiveConstraintComponent"),
    ("Violation", "policy:POL90108", "ig:faceAmount", "DatatypeConstraintComponent"),
    ("Violation", "policy:POL90109", "ig:ownedBy", "ClassConstraintComponent"),
    ("Warning", "policy:POL90110", "^ig:beneficiaryOf", "MinCountConstraintComponent"),
}


@pytest.fixture(scope="module")
def shapes() -> Graph:
    return load_shapes(SHAPES)


@pytest.fixture(scope="module")
def tbox() -> Graph:
    return load_ontology(OWL_FILE)


def key(r) -> tuple[str, str, str, str]:
    return (r.severity, r.focus_node, r.path, r.component)


# ---- fixtures ---------------------------------------------------------------------------------


def test_valid_policy_conforms(shapes: Graph) -> None:
    report = validate_graph(Graph().parse(VALID), shapes)
    assert report.conforms and report.results == ()


def test_invalid_policies_fail_for_exactly_the_expected_reasons(shapes: Graph) -> None:
    report = validate_graph(Graph().parse(INVALID), shapes)
    assert not report.conforms
    assert {key(r) for r in report.results} == EXPECTED_INVALID


def test_results_carry_value_source_shape_and_message(shapes: Graph) -> None:
    report = validate_graph(Graph().parse(INVALID), shapes)
    by_focus = {r.focus_node: r for r in report.results}
    pattern = by_focus["policy:POL90102"]
    assert pattern.value == "POL1" and pattern.source_shape == "igsh:Policy-policyId"
    assert "POL followed by 5 digits" in pattern.message
    assert by_focus["policy:POL90109"].value == "product:PR_FIXTURE"
    assert by_focus["policy:POL90101"].value == ""  # nothing to point at: the value is missing


def test_warning_alone_does_not_break_conformance(shapes: Graph) -> None:
    g = Graph().parse(VALID)
    g.remove((None, IG.beneficiaryOf, POLICY.POL90001))
    report = validate_graph(g, shapes)
    assert report.conforms and report.violations == ()
    assert [key(r) for r in report.warnings] == [
        ("Warning", "policy:POL90001", "^ig:beneficiaryOf", "MinCountConstraintComponent")
    ]


def test_pyshacl_default_would_fail_on_warnings(shapes: Graph) -> None:
    """Why validate_graph passes allow_warnings=True."""
    g = Graph().parse(VALID)
    g.remove((None, IG.beneficiaryOf, POLICY.POL90001))
    conforms, _, _ = validate(g, shacl_graph=shapes)
    assert conforms is False


# ---- the real data -----------------------------------------------------------------------------


def test_built_data_graph_conforms(shapes: Graph, tbox: Graph) -> None:
    gate = run_quality_gate(REPO / "data")
    assert gate.dataset is not None
    g = build_graph(
        gate.dataset,
        load_mapping(REPO / "ontology" / "mapping" / "source_to_ontology.csv"),
        build_inventory(tbox),
        BuildInfo("1.1.0", "1.1.0"),
    )
    report = validate_graph(g, shapes)
    assert report.conforms and report.results == ()


# ---- OWL (open world) vs SHACL (closed world) ------------------------------------------------


def _reason(tbox: Graph, data: Graph) -> Graph:
    g = Graph()
    g += tbox
    g += data
    owlrl.DeductiveClosure(owlrl.OWLRL_Semantics).expand(g)
    return g


def test_missing_value_owl_is_silent_shacl_reports_it(tbox: Graph, shapes: Graph) -> None:
    data = Graph().parse(INVALID)
    closure = _reason(tbox, data)
    assert (None, RDF.type, OWL.Nothing) not in closure  # OWL: no contradiction anywhere
    assert not list(closure.objects(POLICY.POL90101, IG.policyId))  # ...and still no id
    report = validate_graph(data, shapes)
    assert ("Violation", "policy:POL90101", "ig:policyId", "MinCountConstraintComponent") in {
        key(r) for r in report.results
    }


def test_wrong_link_owl_infers_shacl_rejects(tbox: Graph) -> None:
    """A product as owner: OWL's range axiom makes it a Policyholder; SHACL's sh:class rejects."""
    closure = _reason(tbox, Graph().parse(INVALID))
    assert (PRODUCT.PR_FIXTURE, RDF.type, IG.Policyholder) in closure


# ---- the shapes themselves -----------------------------------------------------------------------


def test_shapes_only_use_terms_from_the_ontology(shapes: Graph, tbox: Graph) -> None:
    kinds = build_inventory(tbox).term_kinds()
    ns = str(IG)

    def local(term) -> str:
        assert isinstance(term, URIRef) and str(term).startswith(ns), term
        return str(term)[len(ns) :]

    for path in shapes.objects(None, SH.path):
        prop = shapes.value(path, SH.inversePath) if isinstance(path, BNode) else path
        assert kinds.get(local(prop), "").endswith("_property"), prop
    for cls in [*shapes.objects(None, SH.targetClass), *shapes.objects(None, SH["class"])]:
        assert kinds.get(local(cls)) == "class", cls


def test_property_shapes_are_named_and_explained(shapes: Graph) -> None:
    for node_shape in shapes.subjects(RDF.type, SH.NodeShape):
        for prop in shapes.objects(node_shape, SH.property):
            assert isinstance(prop, URIRef), "named property shapes give stable sh:sourceShape"
            assert shapes.value(prop, SH.message) is not None, prop


def test_shapes_graph_is_valid_shacl(shapes: Graph) -> None:
    """meta-SHACL: the shapes graph itself is checked against the SHACL-for-SHACL shapes.

    The data graph is empty, so there are no focus nodes: only the shapes are being judged.
    """
    conforms, _, text = validate(Graph(), shacl_graph=shapes, meta_shacl=True)
    assert conforms, text


# ---- CLI ----------------------------------------------------------------------------------------


def test_cli_rdf_validate(tmp_path: Path, capsys) -> None:
    env = ["--env-file", str(tmp_path / "none.env"), "--log-level", "WARNING"]
    args = [*env, "rdf", "validate", "--shapes", str(SHAPES)]
    assert main([*args, "--data", str(VALID)]) == EXIT_OK
    assert main([*args, "--data", str(INVALID)]) == EXIT_DATA_INVALID
    out = capsys.readouterr().out
    assert "Violations: 10  Warnings: 1" in out and "Conforms: no" in out
    assert "Warning   policy:POL90110 ^ig:beneficiaryOf" in out  # not hidden behind violations


def test_cli_rdf_validate_without_data_is_usage_error(tmp_path: Path) -> None:
    env = ["--env-file", str(tmp_path / "none.env"), "--log-level", "ERROR"]
    assert main([*env, "rdf", "validate", "--data", str(tmp_path / "missing.ttl")]) == 2
