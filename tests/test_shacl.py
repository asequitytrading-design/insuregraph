"""Tests for SHACL validation (Milestone 4).

The expected results are exact: each invalid fixture record has one known defect, and the tests
assert the full set of (severity, focus node, path, constraint component) — no more, no less.
Boundary cases that must NOT fire (an 18th birthday on the issue date, a 29 February birthday)
are in the same fixtures, so a rule that over-reports fails too.
"""

from __future__ import annotations

import re
from pathlib import Path

import owlrl
import pytest
from pyshacl import validate
from rdflib import OWL, RDF, RDFS, BNode, Graph, Namespace, URIRef
from rdflib.namespace import SH

from insuregraph.cli import EXIT_DATA_INVALID, EXIT_OK, main
from insuregraph.ingestion.gate import run_quality_gate
from insuregraph.ontology.inventory import build_inventory, load_ontology
from insuregraph.ontology.mapping import load_mapping
from insuregraph.profiling import CHECK_DESCRIPTIONS
from insuregraph.rdf.builder import BuildInfo, build_graph
from insuregraph.validation.shacl import load_shapes, validate_graph

REPO = Path(__file__).resolve().parents[1]
SHAPES = REPO / "shacl" / "insuregraph-shapes.ttl"
FIXTURES = REPO / "shacl" / "fixtures"
VALID = FIXTURES / "valid.ttl"
INVALID = FIXTURES / "policy_invalid.ttl"
ENTITIES = FIXTURES / "entities_invalid.ttl"
OWL_FILE = REPO / "ontology" / "insuregraph.owl"
IG = Namespace("https://example.org/insuregraph/ontology#")
POLICY = Namespace("https://example.org/insuregraph/data/policy/")
BENEFICIARY = Namespace("https://example.org/insuregraph/data/beneficiary/")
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

SPARQL = "SPARQLConstraintComponent"
EXPECTED_ENTITIES = {
    ("Violation", "product:PR_BAD", "ig:productId", "PatternConstraintComponent"),
    ("Violation", "customer:CUST9101", "ig:dateOfBirth", "MinCountConstraintComponent"),
    ("Violation", "customer:CUST9102", "ig:customerId", "PatternConstraintComponent"),
    ("Violation", "customer:CUST9103", "ig:annualIncome", "DatatypeConstraintComponent"),
    ("Violation", "customer:CUST9104", "ig:consentMarketing", "DatatypeConstraintComponent"),
    ("Violation", "customer:CUST9105", "ig:firstName", "MinLengthConstraintComponent"),
    ("Violation", "claim:CLM91001", "ig:submittedDate", SPARQL),  # before issue
    ("Violation", "claim:CLM91002", "", "XoneConstraintComponent"),  # APPROVED but paid
    ("Violation", "claim:CLM91003", "", "XoneConstraintComponent"),  # PAID with 0
    ("Violation", "claim:CLM91004", "ig:paidAmount", "LessThanOrEqualsConstraintComponent"),
    ("Violation", "claim:CLM91005", "ig:madeUnder", "ClassConstraintComponent"),
    ("Violation", "claim:CLM91006", "ig:claimType", "InConstraintComponent"),
    ("Violation", "policy:POL91002", "ig:ownedBy", SPARQL),  # 17, one day short
    ("Violation", "policy:POL91004", "ig:ownedBy", SPARQL),  # 29 Feb, non-leap year
    ("Violation", "policy:POL91006", "", SPARQL),  # allocations sum to 90
    ("Violation", "beneficiary:BEN91001", "ig:allocationPct", "MinExclusiveConstraintComponent"),
    ("Violation", "beneficiary:BEN91005", "ig:relationshipToInsured", "InConstraintComponent"),
    ("Warning", "beneficiary:BEN91002", "ig:beneficiaryName", SPARQL),
    ("Warning", "beneficiary:BEN91003", "ig:designatedPerson", SPARQL),
}

#: Every quality-gate check (profiling) -> the SHACL shape(s) that re-check it on the RDF graph,
#: or why it stays a source-contract check only.
PARITY: dict[str, tuple[str, ...] | str] = {
    "header": "CSV structure; no RDF equivalent",
    "whitespace": "CSV lexical issue; values are already trimmed-or-rejected at the boundary",
    "duplicate_key": "One IRI per business key by construction (D5); a duplicate key merges nodes",
    "decimal_precision": "Lexical CSV rule (<= 2 places); not re-checked on RDF",
    "required_value": ("igsh:Policy-policyId", "igsh:Customer-dateOfBirth", "igsh:Claim-claimId"),
    "id_format": ("igsh:Product-productId", "igsh:Customer-customerId", "igsh:Policy-policyId",
                  "igsh:Claim-claimId", "igsh:Beneficiary-beneficiaryId"),
    "date_format": ("igsh:Policy-issueDate", "igsh:Customer-dateOfBirth",
                    "igsh:Claim-submittedDate"),
    "decimal_format": ("igsh:Policy-faceAmount", "igsh:Claim-paidAmount",
                       "igsh:Beneficiary-allocationPct"),
    "negative_amount": ("igsh:Policy-faceAmount", "igsh:Claim-requestedAmount",
                        "igsh:Claim-paidAmount"),
    "integer_format": ("igsh:Customer-annualIncome",),
    "boolean_format": ("igsh:Customer-consentMarketing",),
    "vocabulary": ("igsh:Policy-policyStatus", "igsh:Claim-claimStatus", "igsh:Claim-claimType",
                   "igsh:Customer-customerStatus", "igsh:Beneficiary-relationshipToInsured"),
    "foreign_key": ("igsh:Policy-issuedAs", "igsh:Policy-ownedBy", "igsh:Policy-covers",
                    "igsh:Claim-madeUnder", "igsh:Beneficiary-beneficiaryOf",
                    "igsh:Beneficiary-designatedPerson"),
    "paid_exceeds_requested": ("igsh:Claim-paidAmount",),
    "claim_payment_status": ("igsh:ClaimPaymentRule",),
    "allocation_range": ("igsh:Beneficiary-allocationPct",),
    "allocation_total": ("igsh:AllocationTotalRule",),
    "policy_without_beneficiary": ("igsh:Policy-beneficiary",),
    "future_date": ("igsh:Policy-issueDate", "igsh:Customer-dateOfBirth",
                    "igsh:Claim-submittedDate"),
    "claim_before_issue": ("igsh:ClaimAfterIssueRule",),
    "minor_policyholder": ("igsh:PolicyholderAdultRule",),
    "beneficiary_name_mismatch": ("igsh:BeneficiaryNameRule",),
    "beneficiary_is_insured": ("igsh:BeneficiaryIsInsuredRule",),
}  # fmt: skip


@pytest.fixture(scope="module")
def shapes() -> Graph:
    return load_shapes(SHAPES)


@pytest.fixture(scope="module")
def tbox() -> Graph:
    return load_ontology(OWL_FILE)


def key(r) -> tuple[str, str, str, str]:
    return (r.severity, r.focus_node, r.path, r.component)


# ---- fixtures ---------------------------------------------------------------------------------


def test_valid_fixture_conforms(shapes: Graph) -> None:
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


def _without_designations(path: Path) -> Graph:
    """The valid fixture minus both designation records of POL90001."""
    g = Graph().parse(path)
    for b in (BENEFICIARY.BEN90001, BENEFICIARY.BEN90002):
        g.remove((b, None, None))
    return g


def test_warning_alone_does_not_break_conformance(shapes: Graph) -> None:
    g = _without_designations(VALID)
    report = validate_graph(g, shapes)
    assert report.conforms and report.violations == ()
    assert [key(r) for r in report.warnings] == [
        ("Warning", "policy:POL90001", "^ig:beneficiaryOf", "MinCountConstraintComponent")
    ]


def test_pyshacl_default_would_fail_on_warnings(shapes: Graph) -> None:
    """Why validate_graph passes allow_warnings=True."""
    conforms, _, _ = validate(_without_designations(VALID), shacl_graph=shapes)
    assert conforms is False


def test_invalid_entities_fail_for_exactly_the_expected_reasons(shapes: Graph) -> None:
    report = validate_graph(Graph().parse(ENTITIES), shapes)
    assert not report.conforms
    assert {key(r) for r in report.results} == EXPECTED_ENTITIES


def test_sparql_results_carry_bound_values_and_messages(shapes: Graph) -> None:
    by_focus = {r.focus_node: r for r in validate_graph(Graph().parse(ENTITIES), shapes).results}
    minor = by_focus["policy:POL91002"]
    assert minor.value == "customer:CUST9106" and minor.source_shape == "igsh:PolicyholderAdultRule"
    assert " is 17 on the issue date" in minor.message
    assert by_focus["policy:POL91006"].value == "90.00"
    assert "before its policy was issued on 2021-05-01" in by_focus["claim:CLM91001"].message
    assert by_focus["claim:CLM91002"].source_shape == "igsh:ClaimPaymentRule"


def test_age_boundaries_are_not_reported(shapes: Graph) -> None:
    """Turning 18 on the issue date, and a 29 Feb birthday reached on 1 March, are adults."""
    focus = {r.focus_node for r in validate_graph(Graph().parse(ENTITIES), shapes).results}
    assert "policy:POL91003" not in focus and "policy:POL91005" not in focus


def test_prepared_queries_give_identical_results(shapes: Graph) -> None:
    """The query cache is a pure optimisation: same results as plain pySHACL."""
    data = Graph().parse(ENTITIES)
    assert validate_graph(data, shapes) == validate_graph(data, shapes, prepare_queries=False)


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
    assert report.conforms and report.violations == ()
    # The only findings are the two WARNINGs the quality gate also reports: the layers agree.
    gate_warnings = {(f.check, f.record_id) for f in gate.warnings}
    shacl_warnings = {(r.source_shape, r.focus_node) for r in report.warnings}
    assert gate_warnings == {
        ("beneficiary_is_insured", "BEN00490"),
        ("beneficiary_is_insured", "BEN00510"),
    }
    assert shacl_warnings == {
        ("igsh:BeneficiaryIsInsuredRule", "beneficiary:BEN00490"),
        ("igsh:BeneficiaryIsInsuredRule", "beneficiary:BEN00510"),
    }


def test_every_quality_gate_check_has_a_shacl_counterpart_or_a_reason(shapes: Graph) -> None:
    assert set(PARITY) == set(CHECK_DESCRIPTIONS)
    named = {
        "igsh:" + str(s).split("#", 1)[1]
        for s in shapes.subjects()
        if isinstance(s, URIRef) and str(s).startswith("https://example.org/insuregraph/shapes#")
    }
    for check, target in PARITY.items():
        if isinstance(target, tuple):
            assert set(target) <= named, check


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

    annotations = {RDFS.label, RDFS.comment}
    for path in shapes.objects(None, SH.path):
        prop = shapes.value(path, SH.inversePath) if isinstance(path, BNode) else path
        if prop in annotations:
            continue
        assert kinds.get(local(prop), "").endswith("_property"), prop
    for prop in shapes.objects(None, SH.lessThanOrEquals):
        assert kinds.get(local(prop), "").endswith("_property"), prop
    for cls in [*shapes.objects(None, SH.targetClass), *shapes.objects(None, SH["class"])]:
        assert kinds.get(local(cls)) == "class", cls
    # Terms inside SPARQL text are invisible to RDF parsing: check them as text.
    for query in shapes.objects(None, SH.select):
        for term in re.findall(r"\big:(\w+)", str(query)):
            assert term in kinds, f"ig:{term} in a SPARQL constraint is not in the ontology"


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
