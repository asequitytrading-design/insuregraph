"""Clause → concept and clause → product links in Neo4j, with provenance (Milestone 12c).

    (:Concept {iri, name, label})-[:SUBCLASS_OF]->(:Concept)        the ontology's domain classes
    (:Clause)-[:DEFINES|EXCLUDES|MENTIONS {run_id, methods, confidence, derived_from}]->(:Concept)
    (:Clause)-[:APPLIES_TO {run_id, ...}]->(:Product)
    (:ExtractionRun {run_id, methods, extraction_sha256, generated_at})

- **Concepts come from the ontology**, not from the extractions: all domain classes and their
  hierarchy, so a query can ask for "every Hazard excluded", not only "Suicide". Document and
  PROV-O classes are structure, not concepts, and are not loaded.
- **Only accepted links** (learner decision 3a): both extractors agree. Review items never reach
  the graph. A link without an IRI is refused: there is nothing real to point at.
- **Provenance follows PROV-O** (ontology 1.2.0): one ``ExtractionRun`` node, and every link
  carries its ``run_id``. The run ID is a hash of the extraction inputs, so the same inputs give
  the same run and a reload changes nothing.
- **Links stay re-derivable:** a load deletes links (and run nodes) from any other run first.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from insuregraph.extraction.resolve import Resolution
from insuregraph.graph.loader import DEFAULT_BATCH_SIZE, LoadError, LoadRefused
from insuregraph.graph.neo4j_check import DriverLike
from insuregraph.ontology.inventory import OntologyInventory

RELATIONS = ("DEFINES", "EXCLUDES", "MENTIONS")
CONCEPT_LABELS = ("Concept", "ExtractionRun")
CONCEPT_RELATIONSHIPS = (*RELATIONS, "SUBCLASS_OF")


def run_id_for(inputs: Mapping[str, bytes]) -> str:
    """A stable ID for one set of extraction inputs (method → file bytes)."""
    h = hashlib.sha256()
    for method in sorted(inputs):
        h.update(method.encode() + b"\0" + hashlib.sha256(inputs[method]).digest())
    return h.hexdigest()[:16]


@dataclass
class ConceptRows:
    concepts: list[dict[str, Any]] = field(default_factory=list)
    subclass_of: list[dict[str, Any]] = field(default_factory=list)
    links: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    products: list[dict[str, Any]] = field(default_factory=list)
    run: dict[str, Any] = field(default_factory=dict)


def build_concept_rows(
    resolution: Resolution,
    inv: OntologyInventory,
    run_id: str,
    methods: tuple[str, ...],
    extraction_sha256: Mapping[str, str] | None = None,
) -> ConceptRows:
    domain = [c for c in inv.classes if c.iri.startswith(inv.namespace)]
    domain_iris = {c.iri for c in domain}
    rows = ConceptRows()
    rows.concepts = [{"key": c.iri, "props": {"name": inv.local(c.iri), "label": c.label}}
                     for c in sorted(domain, key=lambda c: c.iri)]  # fmt: skip
    rows.subclass_of = [{"start": c.iri, "end": parent, "props": {}}
                        for c in sorted(domain, key=lambda c: c.iri)
                        for parent in c.superclasses if parent in domain_iris]  # fmt: skip
    missing = sorted({c.concept for c in resolution.concepts if c.iri is None})
    if missing:
        raise LoadRefused(f"Accepted links to concepts with no IRI: {missing}; extend the "
                          "ontology (with approval) before loading them")  # fmt: skip
    unknown = sorted({c.iri for c in resolution.concepts} - domain_iris)
    if unknown:
        raise LoadRefused(f"Accepted links to IRIs that are not domain classes: {unknown}")
    props = {"run_id": run_id, "methods": list(methods), "confidence": 1.0,
             "derived_from": "resolution"}  # fmt: skip
    rows.links = {rel: [] for rel in RELATIONS}
    for c in sorted(resolution.concepts, key=lambda c: (c.clause, c.concept)):
        rows.links[c.relation].append({"start": c.clause, "end": c.iri,
                                       "props": {**props, "confidence": c.confidence}})  # fmt: skip
    for p in sorted(resolution.products, key=lambda p: (p.clause, p.product_id)):
        rows.products.append({"start": p.clause, "end": p.product_id,
                              "props": {**props, "confidence": p.confidence}})  # fmt: skip
    shas = sorted((extraction_sha256 or {}).items())
    rows.run = {"run_id": run_id, "methods": list(methods),
                "extraction_sha256": [f"{m}:{s}" for m, s in shas]}  # fmt: skip
    return rows


def traversal_expected(rows: ConceptRows, governing: list[tuple[str, str]]) -> dict[str, int]:
    """Concept links reachable from each policy through its governing version (offline count)."""
    links = [r["start"] for rel in RELATIONS for r in rows.links.get(rel, [])]
    return {pid: sum(k.startswith(f"{version}#") for k in links) for pid, version in governing}


# ---- load ---------------------------------------------------------------------------------------

CONSTRAINTS = (
    "CREATE CONSTRAINT insuregraph_concept_iri_unique IF NOT EXISTS "
    "FOR (n:Concept) REQUIRE n.iri IS UNIQUE",
    "CREATE CONSTRAINT insuregraph_extractionrun_run_id_unique IF NOT EXISTS "
    "FOR (n:ExtractionRun) REQUIRE n.run_id IS UNIQUE",
)
MERGE_CONCEPTS = ("UNWIND $rows AS row MERGE (n:Concept {iri: row.key}) SET n += row.props "
                  "RETURN count(n) AS n")  # fmt: skip
MERGE_SUBCLASS = (
    "UNWIND $rows AS row MATCH (a:Concept {iri: row.start}) MATCH (b:Concept {iri: row.end}) "
    "MERGE (a)-[r:SUBCLASS_OF]->(b) RETURN count(r) AS n"
)
MERGE_RUN = (
    "MERGE (x:ExtractionRun {run_id: $run.run_id}) "
    "ON CREATE SET x.generated_at = datetime() "
    "SET x.methods = $run.methods, x.extraction_sha256 = $run.extraction_sha256 "
    "RETURN count(x) AS n"
)
REMOVE_OTHER_RUNS = (
    "MATCH (:Clause)-[r:DEFINES|EXCLUDES|MENTIONS]->(:Concept) WHERE r.run_id <> $run_id "
    "DELETE r RETURN count(r) AS n",
    "MATCH (:Clause)-[r:APPLIES_TO]->(:Product) WHERE r.run_id <> $run_id "
    "DELETE r RETURN count(r) AS n",
    "MATCH (x:ExtractionRun) WHERE x.run_id <> $run_id DETACH DELETE x RETURN count(x) AS n",
)


def merge_link(rel_type: str) -> str:
    return (
        "UNWIND $rows AS row MATCH (c:Clause {key: row.start}) "
        "MATCH (k:Concept {iri: row.end}) "
        f"MERGE (c)-[r:{rel_type}]->(k) SET r += row.props RETURN count(r) AS n"
    )


MERGE_CLAUSE_PRODUCT = (
    "UNWIND $rows AS row MATCH (c:Clause {key: row.start}) "
    "MATCH (p:Product {product_id: row.end}) "
    "MERGE (c)-[r:APPLIES_TO]->(p) SET r += row.props RETURN count(r) AS n"
)


@dataclass
class ConceptLoadStats:
    nodes_created: int = 0
    relationships_created: int = 0
    relationships_deleted: int = 0
    rows: dict[str, int] = field(default_factory=dict)


def link_concepts(driver: DriverLike, database: str, rows: ConceptRows,
                  batch_size: int = DEFAULT_BATCH_SIZE) -> ConceptLoadStats:  # fmt: skip
    stats = ConceptLoadStats()

    def run(query: str, **params: Any) -> int:
        records, summary, _ = driver.execute_query(query, database_=database, **params)
        c = summary.counters
        stats.nodes_created += c.nodes_created
        stats.relationships_created += c.relationships_created
        stats.relationships_deleted += c.relationships_deleted
        return int(records[0]["n"]) if records else 0

    def batches(name: str, query: str, items: list[dict[str, Any]], hint: str) -> None:
        for i in range(0, len(items), batch_size):
            batch = items[i : i + batch_size]
            n = run(query, rows=batch)
            if n != len(batch):
                raise LoadError(f"{name}: {len(batch) - n} row(s) found no endpoint ({hint})")
        stats.rows[name] = len(items)

    for query in CONSTRAINTS:
        run(query)
    batches("Concept", MERGE_CONCEPTS, rows.concepts, "unexpected")
    batches("SUBCLASS_OF", MERGE_SUBCLASS, rows.subclass_of, "unexpected")
    run(MERGE_RUN, run=rows.run)
    for query in REMOVE_OTHER_RUNS:
        run(query, run_id=rows.run["run_id"])
    docs_hint = "load the document graph first: insuregraph neo4j load-docs"
    for rel in RELATIONS:
        batches(rel, merge_link(rel), rows.links.get(rel, []), docs_hint)
    batches("APPLIES_TO (clause)", MERGE_CLAUSE_PRODUCT, rows.products, docs_hint)
    return stats


# ---- verification (read-only) -------------------------------------------------------------------

# The M12 acceptance path: Customer → Policy → Product → DocumentVersion → Clause → Concept.
TRAVERSAL = (
    "MATCH (:Customer)<-[:COVERS]-(p:Policy {policy_id: $policy_id})-[:ISSUED_AS]->(:Product)"
    "<-[:APPLIES_TO]-(v:DocumentVersion)-[:HAS_SECTION]->(:Section)-[:CONTAINS_CLAUSE]->"
    "(:Clause)-[:DEFINES|EXCLUDES|MENTIONS]->(:Concept) "
    "WHERE (p)-[:GOVERNED_BY]->(v) RETURN count(*) AS n"
)


def verification_queries() -> dict[str, str]:
    q = {
        "nodes:Concept": "MATCH (n:Concept) RETURN count(n) AS n",
        "relationships:SUBCLASS_OF": "MATCH (:Concept)-[r:SUBCLASS_OF]->(:Concept) "
                                     "RETURN count(r) AS n",
        "extraction_runs": "MATCH (x:ExtractionRun) RETURN count(x) AS n",
    }  # fmt: skip
    q |= {f"links:{rel}": f"MATCH (:Clause)-[r:{rel}]->(:Concept) RETURN count(r) AS n"
          for rel in RELATIONS}  # fmt: skip
    q["clause_applies_to"] = "MATCH (:Clause)-[r:APPLIES_TO]->(:Product) RETURN count(r) AS n"
    q["links_from_other_runs"] = (
        "MATCH (:Clause)-[r:DEFINES|EXCLUDES|MENTIONS|APPLIES_TO]->() "
        "WHERE r.run_id IS NULL OR r.run_id <> $run_id RETURN count(r) AS n"
    )
    return q


def expected_values(rows: ConceptRows) -> dict[str, int]:
    exp = {"nodes:Concept": len(rows.concepts), "relationships:SUBCLASS_OF": len(rows.subclass_of),
           "extraction_runs": 1, "clause_applies_to": len(rows.products),
           "links_from_other_runs": 0}  # fmt: skip
    exp |= {f"links:{rel}": len(rows.links.get(rel, [])) for rel in RELATIONS}
    return exp


@dataclass(frozen=True)
class ConceptCheck:
    name: str
    expected: Any
    actual: Any

    @property
    def ok(self) -> bool:
        return self.expected == self.actual


def verify_concept_links(driver: DriverLike, database: str, rows: ConceptRows,
                         governing: list[tuple[str, str]]) -> list[ConceptCheck]:  # fmt: skip
    from neo4j import RoutingControl

    def read(query: str, **params: Any) -> int:
        records, _, _ = driver.execute_query(query, parameters_=params, database_=database,
                                             routing_=RoutingControl.READ)  # fmt: skip
        return int(records[0]["n"])

    exp = expected_values(rows)
    checks = [ConceptCheck(name, exp[name], read(q, run_id=rows.run["run_id"]))
              for name, q in verification_queries().items()]  # fmt: skip
    for pid, n in traversal_expected(rows, governing).items():
        checks.append(ConceptCheck(f"traversal:{pid}", n, read(TRAVERSAL, policy_id=pid)))
    return checks
