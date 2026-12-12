"""The Neo4j property-graph model and record -> row conversion (pure; no database).

Nodes are keyed by their business ID; relationships follow the documented directions:

    (Policy)-[:ISSUED_AS]->(Product)        (Policy)-[:OWNED_BY]->(Customer)   policyholder
    (Policy)-[:COVERS]->(Customer)  insured (Policy)-[:HAS_CLAIM]->(Claim)
    (Policy)-[:DESIGNATES]->(Beneficiary)   (Beneficiary)-[:IS_PERSON]->(Customer)   (D2)

Value types
- IDs, text, enum values: strings. Dates: ``datetime.date`` (the driver sends a Cypher DATE).
- **Money: integer minor units** (``*_minor``; paise for INR) and **allocations: basis points**
  (``allocation_bp``; 10000 = 100%). Neo4j has no decimal type and floats are inexact
  (53.69 + 46.31 = 100.00000000000001). Conversion is exact or it fails.
- ``email``/``phone`` are not loaded (data minimisation, as D6 for RDF).

Labels and relationship types are fixed constants here. They cannot be Cypher parameters, so
they are never taken from data; every *value* is passed as a parameter.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from typing import Any

from insuregraph.ingestion.readers import Dataset

MINOR_UNITS = Decimal(100)  # INR: 1 rupee = 100 paise; the dataset is INR only
BASIS_POINTS = Decimal(100)  # 1% = 100 bp, so 100.00% = 10000 bp


class GraphModelError(ValueError):
    """A value cannot be represented exactly in the graph."""


def to_minor(amount: Decimal) -> int:
    scaled = amount * MINOR_UNITS
    if scaled != scaled.to_integral_value():
        raise GraphModelError(f"{amount} has more than 2 decimal places")
    return int(scaled)


def to_bp(pct: Decimal) -> int:
    scaled = pct * BASIS_POINTS
    if scaled != scaled.to_integral_value():
        raise GraphModelError(f"{pct} has more than 2 decimal places")
    return int(scaled)


def _v(value: Any) -> Any:
    return value.value if isinstance(value, Enum) else value


@dataclass(frozen=True)
class NodeSpec:
    label: str
    key: str  # unique business key property
    table: str  # Dataset attribute


@dataclass(frozen=True)
class RelSpec:
    type: str
    start: NodeSpec
    end: NodeSpec
    table: str  # rows of this table produce the relationship
    start_field: str  # record field holding the start node's key
    end_field: str  # record field holding the end node's key


PRODUCT = NodeSpec("Product", "product_id", "products")
CUSTOMER = NodeSpec("Customer", "customer_id", "customers")
POLICY = NodeSpec("Policy", "policy_id", "policies")
CLAIM = NodeSpec("Claim", "claim_id", "claims")
BENEFICIARY = NodeSpec("Beneficiary", "beneficiary_id", "beneficiaries")

#: Load order: parents before children, so relationships can find both ends.
NODES: tuple[NodeSpec, ...] = (PRODUCT, CUSTOMER, POLICY, CLAIM, BENEFICIARY)

RELATIONSHIPS: tuple[RelSpec, ...] = (
    RelSpec("ISSUED_AS", POLICY, PRODUCT, "policies", "policy_id", "product_id"),
    RelSpec("OWNED_BY", POLICY, CUSTOMER, "policies", "policy_id", "policyholder_customer_id"),
    RelSpec("COVERS", POLICY, CUSTOMER, "policies", "policy_id", "insured_customer_id"),
    RelSpec("HAS_CLAIM", POLICY, CLAIM, "claims", "policy_id", "claim_id"),
    RelSpec("DESIGNATES", POLICY, BENEFICIARY, "beneficiaries", "policy_id", "beneficiary_id"),
    RelSpec("IS_PERSON", BENEFICIARY, CUSTOMER, "beneficiaries", "beneficiary_id", "customer_id"),
)


def node_properties(table: str, record: Any) -> dict[str, Any]:
    """Explicit, deliberate property set per label (nothing is copied implicitly)."""
    r = record
    if table == "products":
        return {
            "product_id": r.product_id,
            "product_name": r.product_name,
            "product_type": _v(r.product_type),
            "description": r.description,
        }
    if table == "customers":
        return {
            "customer_id": r.customer_id,
            "first_name": r.first_name,
            "last_name": r.last_name,
            "date_of_birth": r.date_of_birth,
            "city": r.city,
            "state": r.state,
            "country": r.country,
            "occupation": r.occupation,
            "annual_income": r.annual_income,
            "customer_status": _v(r.customer_status),
            "consent_marketing": r.consent_marketing,
        }
    if table == "policies":
        return {
            "policy_id": r.policy_id,
            "policy_status": _v(r.policy_status),
            "issue_date": r.issue_date,
            "face_amount_minor": to_minor(r.face_amount),
            "annual_premium_minor": to_minor(r.annual_premium),
            "currency": _v(r.currency),
        }
    if table == "claims":
        return {
            "claim_id": r.claim_id,
            "claim_type": _v(r.claim_type),
            "claim_status": _v(r.claim_status),
            "submitted_date": r.submitted_date,
            "requested_amount_minor": to_minor(r.requested_amount),
            "paid_amount_minor": to_minor(r.paid_amount),
            "currency": _v(r.currency),
        }
    if table == "beneficiaries":
        return {
            "beneficiary_id": r.beneficiary_id,
            "beneficiary_name": r.beneficiary_name,
            "relationship_to_insured": _v(r.relationship_to_insured),
            "allocation_bp": to_bp(r.allocation_pct),
        }
    raise GraphModelError(f"No node model for table {table!r}")


def node_rows(dataset: Dataset, spec: NodeSpec) -> list[dict[str, Any]]:
    return [
        {"key": getattr(r, spec.key), "props": node_properties(spec.table, r)}
        for r in getattr(dataset, spec.table)
    ]


def rel_rows(dataset: Dataset, spec: RelSpec) -> list[dict[str, str]]:
    return [
        {"start": getattr(r, spec.start_field), "end": getattr(r, spec.end_field)}
        for r in getattr(dataset, spec.table)
    ]


def expected_counts(dataset: Dataset) -> tuple[dict[str, int], dict[str, int]]:
    """Node count per label and relationship count per type that a correct load produces."""
    nodes = {s.label: len(getattr(dataset, s.table)) for s in NODES}
    rels = {s.type: len(getattr(dataset, s.table)) for s in RELATIONSHIPS}
    return nodes, rels
