"""Chunk nodes, embeddings and the Neo4j vector index (Milestone 9).

    (:Chunk {key, text, text_sha256, doc_id, version, clause_id, page_start, page_end, ...})
        -[:FROM_CLAUSE]->(:Clause)
    Chunk.emb_<model>      LIST<FLOAT>   one property per embedding model (e.g. emb_bge_m3)
    Chunk.emb_<model>_sha  the text_sha256 that was embedded (skip unchanged chunks on re-runs)
    VECTOR INDEX insuregraph_chunk_<model>  ON Chunk.emb_<model>, cosine, model dimensions

One property and one index **per model**, so M10 can compare models on the same chunks without
re-loading anything. Property and index names come from a validated model slug (they cannot be
Cypher parameters); every value is a parameter.

Idempotency: chunks are MERGEd on their deterministic key. Only chunks whose current text
differs from the text recorded in ``emb_<model>_sha`` are sent to the embedding model.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from insuregraph.graph.loader import DEFAULT_BATCH_SIZE, LoadError
from insuregraph.graph.neo4j_check import DriverLike
from insuregraph.rag.chunks import Chunk
from insuregraph.rag.embeddings import OllamaEmbedder, model_slug

CHUNK_LABELS = ("Chunk",)
CHUNK_RELATIONSHIPS = ("FROM_CLAUSE",)
CHUNK_CONSTRAINT = (
    "CREATE CONSTRAINT insuregraph_chunk_key_unique IF NOT EXISTS "
    "FOR (n:Chunk) REQUIRE n.key IS UNIQUE"
)
CHUNK_NODES = (
    "UNWIND $rows AS row MERGE (c:Chunk {key: row.key}) SET c += row.props RETURN count(c) AS n"
)
FROM_CLAUSE = (
    "UNWIND $rows AS row MATCH (c:Chunk {key: row.key}) MATCH (cl:Clause {key: row.clause}) "
    "MERGE (c)-[r:FROM_CLAUSE]->(cl) RETURN count(r) AS n"
)


def emb_property(model: str) -> str:
    return f"emb_{model_slug(model)}"


def index_name(model: str) -> str:
    return f"insuregraph_chunk_{model_slug(model)}"


def vector_index_cypher(model: str, dimensions: int) -> str:
    return (
        f"CREATE VECTOR INDEX {index_name(model)} IF NOT EXISTS FOR (c:Chunk) "
        f"ON c.{emb_property(model)} OPTIONS {{ indexConfig: {{ "
        f"`vector.dimensions`: {int(dimensions)}, `vector.similarity_function`: 'cosine' }} }}"
    )


# Dynamic property access (c[$prop]) avoids "property does not exist" warnings on a first run.
EMBEDDED_SHAS = "MATCH (c:Chunk) RETURN c.key AS key, c[$sha_prop] AS sha"


def set_embeddings_cypher(model: str) -> str:
    prop = emb_property(model)
    return (
        f"UNWIND $rows AS row MATCH (c:Chunk {{key: row.key}}) "
        f"SET c.{prop} = row.embedding, c.{prop}_sha = row.sha RETURN count(c) AS n"
    )


def search_cypher(model: str) -> str:
    """Vector search with the SEARCH clause (db.index.vector.queryNodes is deprecated)."""
    return (
        f"MATCH (c:Chunk) SEARCH c IN (VECTOR INDEX {index_name(model)} FOR $vector LIMIT $k) "
        "SCORE AS score RETURN c.key AS key, c.doc_id AS doc_id, c.version AS version, "
        "c.clause_id AS clause_id, c.page_start AS page_start, c.page_end AS page_end, "
        "c.text AS text, score ORDER BY score DESC"
    )


@dataclass
class EmbedStats:
    chunks: int = 0
    nodes_created: int = 0
    relationships_created: int = 0
    embedded: int = 0
    skipped: int = 0
    dimensions: int | None = None
    seconds: float = 0.0
    index: str = ""
    notes: list[str] = field(default_factory=list)


def _props(c: Chunk) -> dict[str, Any]:
    return {
        "key": c.key, "text": c.text, "text_sha256": c.text_sha256, "doc_id": c.doc_id,
        "version": c.version, "doc_type": c.doc_type, "clause_id": c.clause_id,
        "section": c.section, "page_start": c.page_start, "page_end": c.page_end,
        "part": c.part, "parts": c.parts, "chars": c.chars, "words": c.words,
    }  # fmt: skip


def load_chunks_and_embed(driver: DriverLike, database: str, chunks: list[Chunk],
                          embedder: OllamaEmbedder,
                          batch_size: int = DEFAULT_BATCH_SIZE) -> EmbedStats:  # fmt: skip
    from neo4j import RoutingControl

    stats = EmbedStats(chunks=len(chunks), index=index_name(embedder.model))

    def write(query: str, rows: list[dict[str, Any]] | None = None) -> int:
        params = {} if rows is None else {"rows": rows}
        records, summary, _ = driver.execute_query(query, database_=database, **params)
        stats.nodes_created += summary.counters.nodes_created
        stats.relationships_created += summary.counters.relationships_created
        return int(records[0]["n"]) if records else 0

    write(CHUNK_CONSTRAINT)
    for i in range(0, len(chunks), batch_size):
        batch = chunks[i : i + batch_size]
        if write(CHUNK_NODES, [{"key": c.key, "props": _props(c)} for c in batch]) != len(batch):
            raise LoadError("Chunk: not every row was written")
        rel_rows = [{"key": c.key, "clause": c.clause_key} for c in batch]
        n = write(FROM_CLAUSE, rel_rows)
        if n != len(batch):
            raise LoadError(f"FROM_CLAUSE: {len(batch) - n} chunk(s) found no Clause; "
                            "run `insuregraph neo4j load-docs` first")  # fmt: skip

    records, _, _ = driver.execute_query(
        EMBEDDED_SHAS, parameters_={"sha_prop": f"{emb_property(embedder.model)}_sha"},
        database_=database, routing_=RoutingControl.READ,
    )  # fmt: skip
    done = {r["key"]: r["sha"] for r in records}
    todo = [c for c in chunks if done.get(c.key) != c.text_sha256]
    stats.skipped = len(chunks) - len(todo)
    if todo:
        started = time.perf_counter()
        vectors = embedder.embed_documents([c.text for c in todo])
        stats.seconds = time.perf_counter() - started
        stats.dimensions = len(vectors[0])
        for i in range(0, len(todo), batch_size):
            rows = [{"key": c.key, "sha": c.text_sha256, "embedding": v}
                    for c, v in zip(todo[i : i + batch_size], vectors[i : i + batch_size],
                                    strict=True)]  # fmt: skip
            write(set_embeddings_cypher(embedder.model), rows)
        stats.embedded = len(todo)
    else:
        stats.dimensions = len(embedder.embed_query("dimension probe"))
    driver.execute_query(vector_index_cypher(embedder.model, stats.dimensions), database_=database)
    return stats


# ---- verification and search (read-only) --------------------------------------------------------


def verification_queries(model: str) -> dict[str, str]:
    prop = emb_property(model)
    return {
        "chunks": "MATCH (c:Chunk) RETURN count(c) AS n",
        "from_clause": "MATCH (:Chunk)-[r:FROM_CLAUSE]->(:Clause) RETURN count(r) AS n",
        "chunks_without_clause": (
            "MATCH (c:Chunk) WHERE NOT (c)-[:FROM_CLAUSE]->(:Clause) RETURN count(c) AS n"
        ),
        "clauses_without_chunk": (
            "MATCH (cl:Clause) WHERE NOT (cl)<-[:FROM_CLAUSE]-(:Chunk) RETURN count(cl) AS n"
        ),
        "embedded": f"MATCH (c:Chunk) WHERE c.{prop} IS NOT NULL RETURN count(c) AS n",
        "stale_embeddings": (
            f"MATCH (c:Chunk) WHERE c.{prop}_sha IS NULL OR c.{prop}_sha <> c.text_sha256 "
            "RETURN count(c) AS n"
        ),
        "chunks_without_pages": (
            "MATCH (c:Chunk) WHERE c.page_start IS NULL OR c.page_end IS NULL RETURN count(c) AS n"
        ),
    }


INDEX_STATE = (
    "SHOW VECTOR INDEXES YIELD name, state, populationPercent "
    "WHERE name = $name RETURN state, populationPercent"
)


def self_match_cypher(model: str) -> str:
    return (
        f"MATCH (s:Chunk {{key: $key}}) WITH s[$prop] AS v MATCH (c:Chunk) "
        f"SEARCH c IN (VECTOR INDEX {index_name(model)} FOR v LIMIT 1) SCORE AS score "
        "RETURN c.key AS key, score"
    )


def search(driver: DriverLike, database: str, embedder: OllamaEmbedder, query: str,
           k: int = 5) -> list[dict[str, Any]]:  # fmt: skip
    from neo4j import RoutingControl

    vector = embedder.embed_query(query)
    records, _, _ = driver.execute_query(
        search_cypher(embedder.model), parameters_={"k": k, "vector": vector},
        database_=database, routing_=RoutingControl.READ,
    )  # fmt: skip
    return [dict(r) for r in records]
