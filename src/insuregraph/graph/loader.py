"""Idempotent, batched, parameterised load of the validated dataset into Neo4j (Milestone 5b).

Order of operations (``load_dataset``):
1. **Guard the target** (read-only): refuse protected databases (``system``, and ``neo4j`` which
   holds the Lab 01 graph in this project) and any database that contains labels or
   relationship types outside our model.
2. **Constraints first**: one uniqueness constraint per business key (``IF NOT EXISTS``). They
   make ``MERGE`` safe under concurrency and give it an index to look keys up.
3. **Nodes, then relationships**, in batches: ``UNWIND $rows AS row MERGE (n:Label {key: row.key})
   SET n += row.props``. Re-running finds the same nodes, so no duplicates are created.
   Relationship batches ``MATCH`` both ends and ``MERGE`` the edge; if fewer rows match than were
   sent, an endpoint is missing and the load stops (no silent gaps).

Gating (the quality gate and SHACL) happens in the caller (``cli.cmd_neo4j_load``) before this
module is asked to write anything.

Cypher safety: labels, types and keys come from ``graph.model`` constants (Cypher cannot take
them as parameters); every value is a parameter. Each batch is one managed transaction
(``execute_query`` retries transient errors), so a failed batch leaves nothing half-written.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from insuregraph.graph.model import (
    NODES,
    RELATIONSHIPS,
    NodeSpec,
    RelSpec,
    node_rows,
    rel_rows,
)
from insuregraph.graph.neo4j_check import DatabaseInventory, DriverLike
from insuregraph.ingestion.readers import Dataset

logger = logging.getLogger(__name__)

PROTECTED_DATABASES = frozenset({"system", "neo4j"})  # neo4j = Lab 01 graph (M5a decision)
DEFAULT_BATCH_SIZE = 500


class LoadRefused(RuntimeError):
    """The target is not safe to write to; nothing was written."""


class LoadError(RuntimeError):
    """The load could not complete as expected."""


@dataclass
class LoadStats:
    constraints_added: int = 0
    nodes_created: int = 0
    relationships_created: int = 0
    properties_set: int = 0
    batches: int = 0
    rows: dict[str, int] = field(default_factory=dict)

    def add(self, counters: Any) -> None:
        self.constraints_added += counters.constraints_added
        self.nodes_created += counters.nodes_created
        self.relationships_created += counters.relationships_created
        self.properties_set += counters.properties_set


# ---- Cypher (built from constants only) ------------------------------------------------------


def constraint_name(spec: NodeSpec) -> str:
    return f"insuregraph_{spec.label.lower()}_{spec.key}_unique"


def constraint_cypher(spec: NodeSpec) -> str:
    return (
        f"CREATE CONSTRAINT {constraint_name(spec)} IF NOT EXISTS "
        f"FOR (n:{spec.label}) REQUIRE n.{spec.key} IS UNIQUE"
    )


def node_cypher(spec: NodeSpec) -> str:
    return (
        f"UNWIND $rows AS row "
        f"MERGE (n:{spec.label} {{{spec.key}: row.key}}) "
        f"SET n += row.props "
        f"RETURN count(n) AS n"
    )


def rel_cypher(spec: RelSpec) -> str:
    return (
        f"UNWIND $rows AS row "
        f"MATCH (a:{spec.start.label} {{{spec.start.key}: row.start}}) "
        f"MATCH (b:{spec.end.label} {{{spec.end.key}: row.end}}) "
        f"MERGE (a)-[r:{spec.type}]->(b) "
        f"RETURN count(r) AS n"
    )


# ---- guard -------------------------------------------------------------------------------------


def guard_target(inv: DatabaseInventory) -> None:
    if inv.database in PROTECTED_DATABASES:
        raise LoadRefused(
            f"Database {inv.database!r} is protected (Lab 01 / system). "
            "Set NEO4J_DATABASE to the dedicated database (insuregraph)."
        )
    if inv.database_status not in ("online", "unknown"):
        raise LoadRefused(f"Database {inv.database!r} is {inv.database_status}, not online")
    # The database may hold the structured graph (M5), the document graph (M8b), chunks (M9) and
    # the links between them (M12); nothing else.
    from insuregraph.graph.chunks import CHUNK_LABELS, CHUNK_RELATIONSHIPS
    from insuregraph.graph.concept_links import CONCEPT_LABELS, CONCEPT_RELATIONSHIPS
    from insuregraph.graph.documents import DOC_LABELS, DOC_RELATIONSHIPS
    from insuregraph.graph.policy_links import LINK_RELATIONSHIPS

    allowed_labels = {s.label for s in NODES} | set(DOC_LABELS) | set(CHUNK_LABELS)
    allowed_labels |= set(CONCEPT_LABELS)
    allowed_types = {s.type for s in RELATIONSHIPS} | set(DOC_RELATIONSHIPS)
    allowed_types |= set(CHUNK_RELATIONSHIPS) | set(LINK_RELATIONSHIPS)
    allowed_types |= set(CONCEPT_RELATIONSHIPS)
    foreign_labels = set(inv.labels) - allowed_labels
    foreign_types = set(inv.relationship_types) - allowed_types
    if foreign_labels or foreign_types:
        raise LoadRefused(
            f"Database {inv.database!r} holds data outside the InsureGraph model "
            f"(labels {sorted(foreign_labels)}, relationships {sorted(foreign_types)}); "
            "refusing to mix graphs."
        )


# ---- load --------------------------------------------------------------------------------------


def _batches(rows: list[dict[str, Any]], size: int):
    for i in range(0, len(rows), size):
        yield rows[i : i + size]


def _write(driver: DriverLike, database: str, query: str, **params: Any) -> tuple[int, Any]:
    records, summary, _ = driver.execute_query(query, database_=database, **params)
    n = records[0]["n"] if records else 0
    return int(n), summary.counters


def load_dataset(
    driver: DriverLike, database: str, dataset: Dataset, batch_size: int = DEFAULT_BATCH_SIZE
) -> LoadStats:
    if batch_size < 1:
        raise ValueError("batch_size must be at least 1")
    stats = LoadStats()

    for spec in NODES:
        _, counters = _write(driver, database, constraint_cypher(spec))
        stats.add(counters)

    for spec in NODES:
        rows = node_rows(dataset, spec)
        for batch in _batches(rows, batch_size):
            n, counters = _write(driver, database, node_cypher(spec), rows=batch)
            if n != len(batch):
                raise LoadError(f"{spec.label}: wrote {n} of {len(batch)} rows in a batch")
            stats.add(counters)
            stats.batches += 1
        stats.rows[spec.label] = len(rows)
        logger.info("Loaded %d %s nodes", len(rows), spec.label)

    for spec in RELATIONSHIPS:
        rows = rel_rows(dataset, spec)
        for batch in _batches(rows, batch_size):
            n, counters = _write(driver, database, rel_cypher(spec), rows=batch)
            if n != len(batch):
                raise LoadError(
                    f"{spec.type}: {len(batch) - n} of {len(batch)} rows found no "
                    f"{spec.start.label}/{spec.end.label} endpoint"
                )
            stats.add(counters)
            stats.batches += 1
        stats.rows[spec.type] = len(rows)
        logger.info("Loaded %d %s relationships", len(rows), spec.type)
    return stats
