"""Tests for ontology inspection, the source-to-ontology mapping, and OWL semantics.

The semantics tests are executable explanations: they pin down what an OWL reasoner actually
concludes from our ontology, which drives the RDF design in Milestone 3.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import owlrl
import pytest
from rdflib import RDF, Graph, Literal, Namespace
from rdflib.compare import isomorphic

from insuregraph.cli import EXIT_DATA_INVALID, EXIT_OK, main
from insuregraph.ontology.inventory import build_inventory, load_ontology, render_markdown
from insuregraph.ontology.mapping import MappingRow, load_mapping, validate_mapping

REPO = Path(__file__).resolve().parents[1]
OWL_FILE = REPO / "ontology" / "insuregraph.owl"
TTL_FILE = REPO / "ontology" / "insuregraph.owl.ttl"
MAPPING = REPO / "ontology" / "mapping" / "source_to_ontology.csv"
IG = Namespace("https://example.org/insuregraph/ontology#")  # ontology terms
D = Namespace("https://example.org/insuregraph/data/")  # example individuals


@pytest.fixture(scope="module")
def tbox() -> Graph:
    return load_ontology(OWL_FILE)


@pytest.fixture(scope="module")
def inv(tbox: Graph):
    return build_inventory(tbox)


@pytest.fixture(scope="module")
def rows():
    return load_mapping(MAPPING)


# ---- inventory: facts read from the file ------------------------------------------------


def test_owl_and_turtle_files_are_the_same_graph(tbox: Graph) -> None:
    assert isomorphic(tbox, Graph().parse(TTL_FILE, format="turtle"))


def test_inventory_counts_and_namespace(inv) -> None:
    assert inv.namespace == "https://example.org/insuregraph/ontology#"
    assert len(inv.classes) == 16 and inv.triple_count == 180
    assert sum(p.kind == "object" for p in inv.properties) == 13
    assert sum(p.kind == "datatype" for p in inv.properties) == 9
    assert inv.restriction_count == 0 and inv.individual_count == 0


def test_role_and_relationship_axioms(inv) -> None:
    owned_by = inv.property("ownedBy")
    assert [inv.local(x) for x in owned_by.domains] == ["Policy"]
    assert [inv.local(x) for x in owned_by.ranges] == ["Policyholder"]
    assert inv.inverses()["ownedBy"] == "owns" and inv.inverses()["owns"] == "ownedBy"
    assert inv.inverses()["hasClaim"] == "madeUnder"
    assert inv.inverses()["designates"] == "beneficiaryOf"


def test_functional_properties(inv) -> None:
    functional = {inv.local(p.iri) for p in inv.properties if p.functional}
    assert functional == {
        "policyId", "policyStatus", "issueDate", "productId", "claimId", "beneficiaryName",
    }  # fmt: skip


def test_customer_is_not_linked_to_any_role_in_the_ontology(inv) -> None:
    """Documented gap: no axiom or property connects :Customer to roles."""
    customer = inv.namespace + "Customer"
    assert all(customer not in p.domains + p.ranges for p in inv.properties)
    assert all(customer not in c.superclasses for c in inv.classes)


def test_committed_inventory_report_is_current(inv) -> None:
    committed = (REPO / "reports" / "ontology_inventory.md").read_text(encoding="utf-8")
    assert committed == render_markdown(inv)


# ---- mapping: honest about what exists ---------------------------------------------------


def test_mapping_is_consistent(rows, inv) -> None:
    assert validate_mapping(rows, inv) == []


def _replace(rows, table: str, column: str, **changes) -> tuple[MappingRow, ...]:
    return tuple(
        dataclasses.replace(r, **changes)
        if (r.source_table, r.source_column) == (table, column)
        else r
        for r in rows
    )


@pytest.mark.parametrize(
    ("table", "column", "changes", "expected"),
    [
        # An invented term claimed as mapped
        ("policies", "annual_premium", {"status": "mapped"}, "does not exist"),
        # A gap whose term actually exists
        ("claims", "claim_status", {"ontology_term": "policyStatus"}, "status should be mapped"),
        # The madeUnder/policyId trap: domain Policy would re-type the claim
        (
            "claims",
            "policy_id",
            {"target_kind": "datatype_property", "ontology_term": "policyId",
             "xsd_datatype": "xsd:string"},
            "reasoner would re-type",
        ),
        # Kind mismatch
        ("policies", "product_id", {"target_kind": "datatype_property"}, "is a object_property"),
        # Datatype disagrees with the property's range
        ("policies", "face_amount", {"xsd_datatype": "xsd:double"}, "differs from range"),
        # A class-by-value target that is not a subclass of the table class
        ("products", "product_type", {"ontology_term": "LIFE=Policy"}, "not a subclass"),
        ("customers", "email", {"ontology_term": "email"}, "must not name"),
        ("customers", "city", {"status": "maybe"}, "unknown status"),
    ],
)  # fmt: skip
def test_mapping_errors_are_detected(rows, inv, table, column, changes, expected) -> None:
    problems = validate_mapping(_replace(rows, table, column, **changes), inv)
    assert any(expected in p for p in problems), problems


def test_mapping_must_cover_every_contract_column(rows, inv) -> None:
    trimmed = tuple(r for r in rows if (r.source_table, r.source_column) != ("claims", "currency"))
    assert "claims.currency: missing from mapping" in validate_mapping(trimmed, inv)
    duplicated = (*rows, rows[0])
    assert any("mapped 2 times" in p for p in validate_mapping(duplicated, inv))


# ---- OWL semantics: what a reasoner concludes from our ontology ----------------------------


def reason(tbox: Graph, *facts) -> Graph:
    g = Graph()
    g += tbox
    for fact in facts:
        g.add(fact)
    owlrl.DeductiveClosure(owlrl.OWLRL_Semantics).expand(g)
    return g


def test_range_axiom_infers_the_role(tbox: Graph) -> None:
    g = reason(tbox, (D.POL00001, IG.ownedBy, D.CUST0074), (D.CUST0074, RDF.type, IG.Customer))
    assert (D.CUST0074, RDF.type, IG.Policyholder) in g  # inferred from rdfs:range
    assert (D.CUST0074, RDF.type, IG.PolicyParty) in g  # ...and up the subclass hierarchy
    assert (D.POL00001, RDF.type, IG.Policy) in g  # inferred from rdfs:domain


def test_inverse_axiom_infers_the_reverse_edge(tbox: Graph) -> None:
    g = reason(tbox, (D.POL00001, IG.hasClaim, D.CLM00001))
    assert (D.CLM00001, IG.madeUnder, D.POL00001) in g


def test_domain_axiom_retypes_misused_property(tbox: Graph) -> None:
    """Why claims.policy_id maps to :madeUnder, never :policyId."""
    g = reason(tbox, (D.CLM00001, RDF.type, IG.Claim), (D.CLM00001, IG.policyId, Literal("POL1")))
    assert (D.CLM00001, RDF.type, IG.Policy) in g


def test_open_world_missing_value_is_not_an_error(tbox: Graph) -> None:
    """OWL infers nothing wrong about a Policy with no issueDate; SHACL (M4) must catch it."""
    g = reason(tbox, (D.POL99999, RDF.type, IG.Policy))
    assert not list(g.triples((D.POL99999, IG.issueDate, None)))
    assert not list(
        g.triples((None, RDF.type, Namespace("http://www.w3.org/2002/07/owl#").Nothing))
    )


# ---- CLI -------------------------------------------------------------------------------------


def test_cli_ontology_commands(tmp_path: Path, capsys) -> None:
    env = ["--env-file", str(tmp_path / "none.env"), "--log-level", "WARNING"]
    out = tmp_path / "inv.md"
    assert main(
        [*env, "ontology", "inventory", "--ontology", str(OWL_FILE), "--out", str(out)]
    ) == (EXIT_OK)
    assert out.read_text().startswith("# Ontology Inventory")
    assert main([*env, "ontology", "mapping", "--ontology", str(OWL_FILE),
                 "--mapping", str(MAPPING)]) == EXIT_OK  # fmt: skip
    assert "total              17    21        2" in capsys.readouterr().out


def test_cli_mapping_failure_exits_one(tmp_path: Path) -> None:
    broken = tmp_path / "m.csv"
    broken.write_text(MAPPING.read_text().replace("annualPremium,gap", "annualPremium,mapped"))
    env = ["--env-file", str(tmp_path / "none.env"), "--log-level", "WARNING"]
    code = main(
        [*env, "ontology", "mapping", "--ontology", str(OWL_FILE), "--mapping", str(broken)]
    )
    assert code == EXIT_DATA_INVALID
