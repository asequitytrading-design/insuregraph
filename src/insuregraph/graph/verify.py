"""Read-only verification of a loaded graph against the validated dataset (Milestone 5b).

Every expected value is computed from the ``Dataset``, so the checks reconcile the graph with
the CSVs rather than with hard-coded numbers:

- node count per label, relationship count per type;
- no node without its business key, no duplicated key;
- cardinality: each record has exactly one edge of each kind it owns (a policy exactly one
  OWNED_BY / COVERS / ISSUED_AS; a claim exactly one incoming HAS_CLAIM; …);
- customers with no relationship at all: as many as the dataset implies;
- allocations per policy sum to 10000 bp (± 1 bp, the profiling tolerance of 0.01 %);
- a sample customer -> policy -> product -> claim traversal returns the dataset's values.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from insuregraph.graph.model import (
    CUSTOMER,
    NODES,
    RELATIONSHIPS,
    RelSpec,
    expected_counts,
    to_bp,
    to_minor,
)
from insuregraph.graph.neo4j_check import DriverLike
from insuregraph.ingestion.readers import Dataset

SAMPLE_QUERY = (
    "MATCH (cu:Customer)<-[:OWNED_BY]-(p:Policy)-[:HAS_CLAIM]->(c:Claim {claim_id: $claim_id}) "
    "MATCH (p)-[:ISSUED_AS]->(pr:Product) "
    "RETURN cu.customer_id AS customer, p.policy_id AS policy, pr.product_id AS product, "
    "c.claim_status AS status, c.paid_amount_minor AS paid_minor"
)


@dataclass(frozen=True)
class Check:
    name: str
    expected: Any
    actual: Any

    @property
    def ok(self) -> bool:
        return self.expected == self.actual


@dataclass(frozen=True)
class VerificationReport:
    database: str
    checks: tuple[Check, ...]

    @property
    def passed(self) -> bool:
        return all(c.ok for c in self.checks)

    @property
    def failures(self) -> tuple[Check, ...]:
        return tuple(c for c in self.checks if not c.ok)


def _owner_is_start(spec: RelSpec) -> bool:
    return spec.start.table == spec.table


def cardinality_cypher(spec: RelSpec) -> str:
    """Count records that do not have exactly one edge of this kind."""
    if _owner_is_start(spec):
        owner, pattern = spec.start, f"(x)-[:{spec.type}]->(:{spec.end.label})"
    else:
        owner, pattern = spec.end, f"(x)<-[:{spec.type}]-(:{spec.start.label})"
    return f"MATCH (x:{owner.label}) WHERE COUNT {{ {pattern} }} <> 1 RETURN count(x) AS n"


def verification_queries() -> dict[str, str]:
    """Check name -> read-only Cypher returning one integer ``n``."""
    q: dict[str, str] = {}
    for s in NODES:
        q[f"nodes:{s.label}"] = f"MATCH (n:{s.label}) RETURN count(n) AS n"
        q[f"missing_key:{s.label}"] = (
            f"MATCH (n:{s.label}) WHERE n.{s.key} IS NULL RETURN count(n) AS n"
        )
        q[f"duplicate_key:{s.label}"] = (
            f"MATCH (n:{s.label}) WITH n.{s.key} AS k, count(*) AS c WHERE c > 1 "
            f"RETURN count(k) AS n"
        )
    for r in RELATIONSHIPS:
        q[f"relationships:{r.type}"] = f"MATCH ()-[r:{r.type}]->() RETURN count(r) AS n"
        q[f"cardinality:{r.type}"] = cardinality_cypher(r)
    q["unlinked:Customer"] = "MATCH (c:Customer) WHERE NOT (c)--() RETURN count(c) AS n"
    q["allocation_total:Policy"] = (
        "MATCH (p:Policy)-[:DESIGNATES]->(b:Beneficiary) "
        "WITH p, sum(b.allocation_bp) AS total WHERE abs(total - 10000) > 1 "
        "RETURN count(p) AS n"
    )
    # Structured labels only: the same database also holds the document graph (M8b).
    q["total_nodes"] = f"MATCH (n:{'|'.join(s.label for s in NODES)}) RETURN count(n) AS n"
    return q


def expected_values(dataset: Dataset) -> dict[str, Any]:
    nodes, rels = expected_counts(dataset)
    exp: dict[str, Any] = {}
    for s in NODES:
        exp[f"nodes:{s.label}"] = nodes[s.label]
        exp[f"missing_key:{s.label}"] = 0
        exp[f"duplicate_key:{s.label}"] = 0
    for r in RELATIONSHIPS:
        exp[f"relationships:{r.type}"] = rels[r.type]
        exp[f"cardinality:{r.type}"] = 0
    linked = {p.policyholder_customer_id for p in dataset.policies}
    linked |= {p.insured_customer_id for p in dataset.policies}
    linked |= {b.customer_id for b in dataset.beneficiaries}
    exp["unlinked:Customer"] = len(
        {c.customer_id for c in getattr(dataset, CUSTOMER.table)} - linked
    )
    totals: dict[str, int] = {}
    for b in dataset.beneficiaries:
        totals[b.policy_id] = totals.get(b.policy_id, 0) + to_bp(b.allocation_pct)
    exp["allocation_total:Policy"] = sum(1 for t in totals.values() if abs(t - 10000) > 1)
    exp["total_nodes"] = sum(nodes.values())
    return exp


def _read(driver: DriverLike, database: str, query: str, **params: Any) -> list[dict[str, Any]]:
    from neo4j import RoutingControl

    records, _, _ = driver.execute_query(
        query, database_=database, routing_=RoutingControl.READ, **params
    )
    return [dict(r) for r in records]


def sample_expected(dataset: Dataset) -> dict[str, Any]:
    claim = dataset.claims[0]
    policy = next(p for p in dataset.policies if p.policy_id == claim.policy_id)
    return {
        "customer": policy.policyholder_customer_id,
        "policy": policy.policy_id,
        "product": policy.product_id,
        "status": claim.claim_status.value,
        "paid_minor": to_minor(claim.paid_amount),
    }


def verify_graph(driver: DriverLike, database: str, dataset: Dataset) -> VerificationReport:
    expected = expected_values(dataset)
    checks = [
        Check(name, expected[name], int(_read(driver, database, query)[0]["n"]))
        for name, query in verification_queries().items()
    ]
    sample = sample_expected(dataset)
    rows = _read(driver, database, SAMPLE_QUERY, claim_id=dataset.claims[0].claim_id)
    checks.append(Check(f"sample_traversal:{dataset.claims[0].claim_id}", [sample], rows))
    return VerificationReport(database=database, checks=tuple(checks))
