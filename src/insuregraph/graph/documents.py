"""Load the parsed document structure into Neo4j idempotently, with provenance (Milestone 8b).

Graph model (labels and types are constants here; every value is a parameter):

    (:Document {doc_id, doc_type})-[:HAS_VERSION]->(:DocumentVersion {key: "PW-DIS-OWN@2", ...})
    (:DocumentVersion)-[:HAS_SECTION]->(:Section {key: "PW-DIS-OWN@2#s4"})
    (:Section)-[:CONTAINS_CLAUSE]->(:Clause {key: "PW-DIS-OWN@2#PW-DIS-OWN-4.1", clause_id, ...})
    (:Clause)-[:HAS_TABLE]->(:Table {key: "...#t1", rows_json})
    (:Clause)-[:SUPERSEDES {text_changed}]->(:Clause)           same clause, previous version
    (:DocumentVersion)-[:HAS_RENDITION]->(:Rendition {key: "PW-DIS-OWN@2.pdf", format, sha256})
    (:DocumentVersion)-[:APPLIES_TO]->(:Product)                 bridge to the structured graph

Rules
- **Versions are immutable.** Reloading a version with the same source checksum changes
  nothing; a *different* checksum for an existing version is refused (bump the version).
- **One canonical parse per version: the PDF parse** (what production ingests; it carries
  page ranges). The DOCX and HTML parses must agree with it on every clause and table, which
  is a cross-check that needs no ground truth. Any disagreement or parser warning refuses the
  load.
- **Gold annotations are never loaded.** They are the answer key for later extraction
  (M12) and evaluation; in the graph they would leak answers to retrieval.
- Policy → wording stays a version-aware *query* here (issue date within effective dates via
  ``APPLIES_TO``); direct ``GOVERNED_BY`` edges are derived in M12 (ADR-0002).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from insuregraph.corpus.validate import CatalogEntry
from insuregraph.documents.model import ParsedDocument, normalise
from insuregraph.graph.loader import DEFAULT_BATCH_SIZE, LoadError, LoadRefused
from insuregraph.graph.neo4j_check import DriverLike

DOC_LABELS = ("Document", "DocumentVersion", "Section", "Clause", "Table", "Rendition")
DOC_RELATIONSHIPS = (
    "HAS_VERSION", "HAS_SECTION", "CONTAINS_CLAUSE", "HAS_TABLE", "SUPERSEDES",
    "HAS_RENDITION", "APPLIES_TO",
)  # fmt: skip
KEYS = {
    "Document": "doc_id", "DocumentVersion": "key", "Section": "key", "Clause": "key",
    "Table": "key", "Rendition": "key",
}  # fmt: skip
CANONICAL_FORMAT = "pdf"


def version_key(doc_id: str, version: int) -> str:
    return f"{doc_id}@{version}"


@dataclass
class DocumentRows:
    """Everything to MERGE, as parameter rows (built offline, testable without Neo4j)."""

    nodes: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    rels: dict[str, list[dict[str, Any]]] = field(default_factory=dict)

    def add_node(self, label: str, key: str, props: dict[str, Any]) -> None:
        self.nodes.setdefault(label, []).append({"key": key, "props": props})

    def add_rel(
        self, rel_type: str, start: str, end: str, props: dict[str, Any] | None = None
    ) -> None:
        self.rels.setdefault(rel_type, []).append(
            {"start": start, "end": end, "props": props or {}}
        )


# Relationship type -> (start label, end label)
ENDPOINTS = {
    "HAS_VERSION": ("Document", "DocumentVersion"),
    "HAS_SECTION": ("DocumentVersion", "Section"),
    "CONTAINS_CLAUSE": ("Section", "Clause"),
    "HAS_TABLE": ("Clause", "Table"),
    "SUPERSEDES": ("Clause", "Clause"),
    "HAS_RENDITION": ("DocumentVersion", "Rendition"),
    "APPLIES_TO": ("DocumentVersion", "Product"),
}
END_KEY = {**KEYS, "Product": "product_id"}


def _clause_signature(doc: ParsedDocument) -> dict[str, tuple[str, tuple]]:
    return {c.clause_id: (normalise(c.text), tuple(map(tuple, c.tables))) for c in doc.clauses}


def check_agreement(parses: dict[str, ParsedDocument]) -> list[str]:
    """Problems if the formats disagree with the canonical parse or emitted warnings."""
    problems = []
    canonical = parses.get(CANONICAL_FORMAT)
    if canonical is None:
        return [f"no {CANONICAL_FORMAT} parse"]
    base = _clause_signature(canonical)
    for fmt, doc in sorted(parses.items()):
        name = f"{doc.doc_id} v{doc.version} {fmt}"
        problems += [f"{name}: parser warning: {w}" for w in doc.warnings]
        if fmt == CANONICAL_FORMAT:
            continue
        other = _clause_signature(doc)
        if set(other) != set(base):
            problems.append(f"{name}: clauses differ from {CANONICAL_FORMAT}: "
                            f"{sorted(set(other) ^ set(base))}")  # fmt: skip
        differing = [cid for cid in sorted(set(other) & set(base)) if other[cid] != base[cid]]
        problems += [f"{name}: {cid} differs from {CANONICAL_FORMAT}" for cid in differing]
        if (doc.doc_id, doc.version, doc.effective_from, doc.effective_to) != (
            canonical.doc_id, canonical.version, canonical.effective_from, canonical.effective_to
        ):  # fmt: skip
            problems.append(f"{name}: metadata differs from {CANONICAL_FORMAT}")
    return problems


def build_rows(
    entries: list[CatalogEntry],
    parses: dict[tuple[str, int], dict[str, ParsedDocument]],
    renditions: dict[tuple[str, int], dict[str, dict[str, Any]]],
    source_sha: dict[tuple[str, int], str],
) -> DocumentRows:
    rows = DocumentRows()
    for doc_id in sorted({e.doc_id for e in entries}):
        first = next(e for e in entries if e.doc_id == doc_id)
        rows.add_node("Document", doc_id, {"doc_id": doc_id, "doc_type": first.doc_type,
                                           "synthetic": True})  # fmt: skip
    for e in sorted(entries, key=lambda e: (e.doc_id, e.version)):
        vkey = version_key(e.doc_id, e.version)
        canonical = parses[(e.doc_id, e.version)][CANONICAL_FORMAT]
        rows.add_node("DocumentVersion", vkey, {
            "key": vkey, "doc_id": e.doc_id, "version": e.version, "doc_type": e.doc_type,
            "title": canonical.title, "effective_from": e.effective_from,
            "effective_to": e.effective_to, "source_sha256": source_sha[(e.doc_id, e.version)],
            "canonical_format": CANONICAL_FORMAT, "pages": canonical.pages,
        })  # fmt: skip
        rows.add_rel("HAS_VERSION", e.doc_id, vkey)
        for product in e.products:
            rows.add_rel("APPLIES_TO", vkey, product)
        for fmt, info in sorted(renditions[(e.doc_id, e.version)].items()):
            rkey = f"{vkey}.{fmt}"
            rows.add_node("Rendition", rkey, {"key": rkey, "format": fmt, "path": info["path"],
                                              "sha256": info["sha256"], "bytes": info["bytes"],
                                              "pages": info.get("pages")})  # fmt: skip
            rows.add_rel("HAS_RENDITION", vkey, rkey)
        for number, title in canonical.sections:
            skey = f"{vkey}#s{number}"
            rows.add_node("Section", skey, {"key": skey, "number": number, "title": title,
                                            "doc_id": e.doc_id, "version": e.version})  # fmt: skip
            rows.add_rel("HAS_SECTION", vkey, skey)
        for c in canonical.clauses:
            ckey = f"{vkey}#{c.clause_id}"
            rows.add_node("Clause", ckey, {
                "key": ckey, "clause_id": c.clause_id, "number": c.number, "title": c.title,
                "text": c.text, "doc_id": e.doc_id, "version": e.version,
                "page_start": c.page_start, "page_end": c.page_end,
                "source_format": CANONICAL_FORMAT,
            })  # fmt: skip
            rows.add_rel("CONTAINS_CLAUSE", f"{vkey}#s{c.section}", ckey)
            for i, table in enumerate(c.tables, start=1):
                tkey = f"{ckey}#t{i}"
                rows.add_node("Table", tkey, {"key": tkey, "rows_json": json.dumps(table),
                                              "n_rows": len(table)})  # fmt: skip
                rows.add_rel("HAS_TABLE", ckey, tkey)
            previous = parses.get((e.doc_id, e.version - 1), {}).get(CANONICAL_FORMAT)
            old = previous.clause(c.clause_id) if previous else None
            if old is not None:
                changed = (normalise(old.text), old.tables) != (normalise(c.text), c.tables)
                old_key = f"{version_key(e.doc_id, e.version - 1)}#{c.clause_id}"
                rows.add_rel("SUPERSEDES", ckey, old_key, {"text_changed": changed})
    return rows


# ---- Cypher (constants only) ----------------------------------------------------------------


def constraint_cypher(label: str) -> str:
    return (
        f"CREATE CONSTRAINT insuregraph_{label.lower()}_{KEYS[label]}_unique IF NOT EXISTS "
        f"FOR (n:{label}) REQUIRE n.{KEYS[label]} IS UNIQUE"
    )


def node_cypher(label: str) -> str:
    return (f"UNWIND $rows AS row MERGE (n:{label} {{{KEYS[label]}: row.key}}) "
            f"SET n += row.props RETURN count(n) AS n")  # fmt: skip


def rel_cypher(rel_type: str) -> str:
    start, end = ENDPOINTS[rel_type]
    return (
        f"UNWIND $rows AS row "
        f"MATCH (a:{start} {{{END_KEY[start]}: row.start}}) "
        f"MATCH (b:{end} {{{END_KEY[end]}: row.end}}) "
        f"MERGE (a)-[r:{rel_type}]->(b) SET r += row.props RETURN count(r) AS n"
    )


EXISTING_VERSIONS = "MATCH (v:DocumentVersion) RETURN v.key AS key, v.source_sha256 AS sha"


@dataclass
class DocLoadStats:
    nodes_created: int = 0
    relationships_created: int = 0
    constraints_added: int = 0
    rows: dict[str, int] = field(default_factory=dict)


def check_immutable(driver: DriverLike, database: str, rows: DocumentRows,
                    existing_labels: set[str] | None = None) -> None:  # fmt: skip
    """Refuse to overwrite a loaded version whose source changed (versions are immutable)."""
    from neo4j import RoutingControl

    if existing_labels is not None and "DocumentVersion" not in existing_labels:
        return  # first load: nothing to compare (and querying a missing label raises a warning)

    records, _, _ = driver.execute_query(EXISTING_VERSIONS, database_=database,
                                         routing_=RoutingControl.READ)  # fmt: skip
    existing = {r["key"]: r["sha"] for r in records}
    changed = [
        row["key"]
        for row in rows.nodes.get("DocumentVersion", [])
        if row["key"] in existing and existing[row["key"]] != row["props"]["source_sha256"]
    ]
    if changed:
        raise LoadRefused(
            f"Published versions are immutable, but the source of {changed} changed since it "
            "was loaded; give the changed document a new version in corpus/catalog.csv"
        )


def load_documents(driver: DriverLike, database: str, rows: DocumentRows,
                   batch_size: int = DEFAULT_BATCH_SIZE,
                   existing_labels: set[str] | None = None) -> DocLoadStats:  # fmt: skip
    check_immutable(driver, database, rows, existing_labels)
    stats = DocLoadStats()

    def run(query: str, batch: list[dict[str, Any]] | None = None) -> int:
        params = {} if batch is None else {"rows": batch}
        records, summary, _ = driver.execute_query(query, database_=database, **params)
        c = summary.counters
        stats.nodes_created += c.nodes_created
        stats.relationships_created += c.relationships_created
        stats.constraints_added += c.constraints_added
        return int(records[0]["n"]) if records else 0

    for label in DOC_LABELS:
        run(constraint_cypher(label))
    for label in DOC_LABELS:
        items = rows.nodes.get(label, [])
        for i in range(0, len(items), batch_size):
            batch = items[i : i + batch_size]
            if run(node_cypher(label), batch) != len(batch):
                raise LoadError(f"{label}: not every row was written")
        stats.rows[label] = len(items)
    for rel_type in DOC_RELATIONSHIPS:
        items = rows.rels.get(rel_type, [])
        for i in range(0, len(items), batch_size):
            batch = items[i : i + batch_size]
            n = run(rel_cypher(rel_type), batch)
            if n != len(batch):
                start, end = ENDPOINTS[rel_type]
                hint = " (load the structured graph first: insuregraph neo4j load)" \
                    if end == "Product" else ""  # fmt: skip
                raise LoadError(f"{rel_type}: {len(batch) - n} row(s) found no {start}/{end}{hint}")
        stats.rows[rel_type] = len(items)
    return stats


# ---- verification (read-only) -----------------------------------------------------------------

IN_FORCE_WORDING = (
    "MATCH (p:Policy {policy_id: $policy_id})-[:ISSUED_AS]->(:Product)"
    "<-[:APPLIES_TO]-(v:DocumentVersion {doc_type: $doc_type}) "
    "WHERE v.effective_from <= p.issue_date "
    "AND (v.effective_to IS NULL OR p.issue_date <= v.effective_to) "
    "RETURN v.key AS key"
)


def verification_queries() -> dict[str, str]:
    q = {f"nodes:{label}": f"MATCH (n:{label}) RETURN count(n) AS n" for label in DOC_LABELS}
    q |= {f"relationships:{t}": f"MATCH ()-[r:{t}]->() RETURN count(r) AS n"
          for t in DOC_RELATIONSHIPS}  # fmt: skip
    q["superseded_changed"] = (
        "MATCH ()-[r:SUPERSEDES]->() WHERE r.text_changed RETURN count(r) AS n"
    )
    q["clauses_without_pages"] = (
        "MATCH (c:Clause) WHERE c.page_start IS NULL OR c.page_end IS NULL RETURN count(c) AS n"
    )
    q["orphan_clauses"] = (
        "MATCH (c:Clause) WHERE NOT (c)<-[:CONTAINS_CLAUSE]-(:Section) RETURN count(c) AS n"
    )
    return q


def expected_values(rows: DocumentRows) -> dict[str, int]:
    exp = {f"nodes:{label}": len(rows.nodes.get(label, [])) for label in DOC_LABELS}
    exp |= {f"relationships:{t}": len(rows.rels.get(t, [])) for t in DOC_RELATIONSHIPS}
    exp["superseded_changed"] = sum(
        r["props"]["text_changed"] for r in rows.rels.get("SUPERSEDES", [])
    )
    exp["clauses_without_pages"] = 0
    exp["orphan_clauses"] = 0
    return exp


@dataclass(frozen=True)
class DocCheck:
    name: str
    expected: Any
    actual: Any

    @property
    def ok(self) -> bool:
        return self.expected == self.actual


def verify_documents(driver: DriverLike, database: str, rows: DocumentRows,
                     version_cases: list[tuple[str, str]]) -> list[DocCheck]:  # fmt: skip
    """Counts reconcile with the rows; each (policy, wording key) pair resolves version-aware."""
    from neo4j import RoutingControl

    def read(query: str, **params: Any) -> list[dict[str, Any]]:
        records, _, _ = driver.execute_query(query, parameters_=params, database_=database,
                                             routing_=RoutingControl.READ)  # fmt: skip
        return [dict(r) for r in records]

    expected = expected_values(rows)
    checks = [DocCheck(name, expected[name], int(read(q)[0]["n"]))
              for name, q in verification_queries().items()]  # fmt: skip
    for policy_id, wording_key in version_cases:
        keys = [r["key"] for r in read(IN_FORCE_WORDING, policy_id=policy_id,
                                       doc_type="policy_wording")]  # fmt: skip
        checks.append(DocCheck(f"in_force_wording:{policy_id}", [wording_key], keys))
    return checks
