"""GOVERNED_BY: each policy → the wording version in force on its issue date (Milestone 12b).

    (:Policy)-[:GOVERNED_BY {derived_from, rule}]->(:DocumentVersion {doc_type: "policy_wording"})

ADR-0002 fixes the rules: a version is in force on day *d* if ``effective_from ≤ d ≤
effective_to`` (an empty end means still in force), and every policy issue date falls in exactly
one wording version of its product. The edges are **derived from the catalog, never inferred by a
model**, so the derivation runs offline (testable without Neo4j) and fails loudly on a gap or an
overlap instead of guessing.

Only policy wordings govern. Shared definitions, claims guides and brochures stay reachable
through ``(:Product)<-[:APPLIES_TO]-(:DocumentVersion)`` with their own dates: they are not the
contract.

Derived edges must stay re-derivable: a reload first deletes any ``GOVERNED_BY`` from a policy
to a version other than the one derived now (e.g. after a catalog correction), then MERGEs.
Verification cross-checks the edges against the M8b in-force *query*: two independent
computations of the same answer.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from insuregraph.corpus.validate import CatalogEntry
from insuregraph.graph.documents import version_key
from insuregraph.graph.loader import DEFAULT_BATCH_SIZE, LoadError
from insuregraph.graph.neo4j_check import DriverLike

GOVERNED_BY = "GOVERNED_BY"
LINK_RELATIONSHIPS = (GOVERNED_BY,)
WORDING = "policy_wording"
DERIVATION = {"derived_from": "catalog", "rule": "issue_date within effective_from..effective_to"}
MAX_LISTED = 5


class GovernanceError(ValueError):
    """The catalog does not give exactly one wording for some policy (ADR-0002 coverage rule)."""


@dataclass(frozen=True)
class PolicyFacts:
    policy_id: str
    product_id: str
    issue_date: date


def governing_rows(
    entries: Iterable[CatalogEntry], policies: Iterable[PolicyFacts]
) -> list[dict[str, Any]]:
    """One row per policy: its wording version. Raises on any policy with zero or several."""
    wordings = [e for e in entries if e.doc_type == WORDING]
    rows, problems = [], []
    for p in sorted(policies, key=lambda p: p.policy_id):
        found = [e for e in wordings if p.product_id in e.products and e.in_force(p.issue_date)]
        if len(found) != 1:
            what = "no wording" if not found else f"{len(found)} wordings"
            keys = ", ".join(version_key(e.doc_id, e.version) for e in found)
            problems.append(f"{p.policy_id} ({p.product_id}, issued {p.issue_date}): {what}"
                            + (f" ({keys})" if keys else ""))  # fmt: skip
            continue
        e = found[0]
        rows.append({"start": p.policy_id, "end": version_key(e.doc_id, e.version),
                     "props": dict(DERIVATION)})  # fmt: skip
    if problems:
        shown = "; ".join(problems[:MAX_LISTED])
        more = f" and {len(problems) - MAX_LISTED} more" if len(problems) > MAX_LISTED else ""
        raise GovernanceError(f"Coverage rule violated for {len(problems)} policies: {shown}{more}")
    return rows


def rows_by_version(rows: Iterable[dict[str, Any]]) -> dict[str, int]:
    return dict(sorted(Counter(r["end"] for r in rows).items()))


REMOVE_STALE = (
    "UNWIND $rows AS row "
    "MATCH (p:Policy {policy_id: row.start})-[r:GOVERNED_BY]->(v:DocumentVersion) "
    "WHERE v.key <> row.end DELETE r RETURN count(r) AS n"
)
MERGE_GOVERNED_BY = (
    "UNWIND $rows AS row "
    "MATCH (p:Policy {policy_id: row.start}) "
    "MATCH (v:DocumentVersion {key: row.end}) "
    "MERGE (p)-[r:GOVERNED_BY]->(v) SET r += row.props RETURN count(r) AS n"
)


@dataclass
class LinkStats:
    created: int = 0
    removed: int = 0
    rows: int = 0
    per_version: dict[str, int] = field(default_factory=dict)


def link_policies(driver: DriverLike, database: str, rows: list[dict[str, Any]],
                  batch_size: int = DEFAULT_BATCH_SIZE) -> LinkStats:  # fmt: skip
    stats = LinkStats(rows=len(rows), per_version=rows_by_version(rows))
    for i in range(0, len(rows), batch_size):
        batch = rows[i : i + batch_size]
        _, summary, _ = driver.execute_query(REMOVE_STALE, database_=database, rows=batch)
        stats.removed += summary.counters.relationships_deleted
        records, summary, _ = driver.execute_query(MERGE_GOVERNED_BY, database_=database,
                                                   rows=batch)  # fmt: skip
        stats.created += summary.counters.relationships_created
        n = int(records[0]["n"]) if records else 0
        if n != len(batch):
            raise LoadError(
                f"GOVERNED_BY: {len(batch) - n} row(s) found no Policy/DocumentVersion "
                "(load both graphs first: insuregraph neo4j load, then neo4j load-docs)"
            )
    return stats


# ---- verification (read-only) -------------------------------------------------------------------

_IN_FORCE = (
    "v.effective_from <= p.issue_date "
    "AND (v.effective_to IS NULL OR p.issue_date <= v.effective_to)"
)


def verification_queries() -> dict[str, str]:
    return {
        "relationships:GOVERNED_BY": "MATCH (:Policy)-[r:GOVERNED_BY]->() RETURN count(r) AS n",
        "policies_without_wording": (
            "MATCH (p:Policy) WHERE NOT (p)-[:GOVERNED_BY]->(:DocumentVersion) RETURN count(p) AS n"
        ),
        "policies_with_several_wordings": (
            "MATCH (p:Policy)-[r:GOVERNED_BY]->() WITH p, count(r) AS c WHERE c > 1 "
            "RETURN count(p) AS n"
        ),
        "outside_effective_dates": (
            "MATCH (p:Policy)-[:GOVERNED_BY]->(v:DocumentVersion) "
            f"WHERE NOT ({_IN_FORCE}) RETURN count(p) AS n"
        ),
        "not_a_policy_wording": (
            "MATCH (:Policy)-[:GOVERNED_BY]->(v:DocumentVersion) "
            f"WHERE v.doc_type <> '{WORDING}' RETURN count(v) AS n"
        ),
        "disagrees_with_in_force_query": (  # the M8b query, computed independently in Cypher
            "MATCH (p:Policy)-[:GOVERNED_BY]->(g:DocumentVersion) "
            "OPTIONAL MATCH (p)-[:ISSUED_AS]->(:Product)"
            f"<-[:APPLIES_TO]-(v:DocumentVersion {{doc_type: '{WORDING}'}}) "
            f"WHERE {_IN_FORCE} "
            "WITH p, g, collect(v.key) AS in_force WHERE in_force <> [g.key] "
            "RETURN count(p) AS n"
        ),
    }


GOVERNING_VERSION = (
    "MATCH (:Policy {policy_id: $policy_id})-[:GOVERNED_BY]->(v:DocumentVersion) "
    "RETURN v.key AS key"
)


@dataclass(frozen=True)
class LinkCheck:
    name: str
    expected: Any
    actual: Any

    @property
    def ok(self) -> bool:
        return self.expected == self.actual


def verify_policy_links(driver: DriverLike, database: str, rows: list[dict[str, Any]],
                        gold_cases: list[tuple[str, str]]) -> list[LinkCheck]:  # fmt: skip
    from neo4j import RoutingControl

    def read(query: str, **params: Any) -> list[dict[str, Any]]:
        records, _, _ = driver.execute_query(query, parameters_=params, database_=database,
                                             routing_=RoutingControl.READ)  # fmt: skip
        return [dict(r) for r in records]

    expected = {name: 0 for name in verification_queries()}
    expected["relationships:GOVERNED_BY"] = len(rows)
    checks = [LinkCheck(name, expected[name], int(read(q)[0]["n"]))
              for name, q in verification_queries().items()]  # fmt: skip
    for policy_id, key in gold_cases:
        got = [r["key"] for r in read(GOVERNING_VERSION, policy_id=policy_id)]
        checks.append(LinkCheck(f"gold:{policy_id}", [key], got))
    return checks
