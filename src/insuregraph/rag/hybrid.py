"""Hybrid retrieval: graph scope and graph pins, then vector ranking (Milestone 13b).

The M10 baseline embeds the question and asks the vector index for the nearest chunks of the
whole corpus. Hybrid retrieval first asks the graph what is relevant (``graph_context``):

1. **Scope (filter, then rank).** When the graph fixes the versions in scope (a policy's
   GOVERNED_BY wording, a document's versions, a product's documents), only those versions'
   chunks are ranked, by exact cosine similarity (``vector.similarity.cosine``, the same score
   scale as the index). Clauses of other versions and documents cannot be retrieved: the
   2022 brochure's "60 days" never reaches a policy issued in 2017.
2. **Pins (decision 2a).** When the question names a relation, clauses the graph links by it
   are placed first: "definition" → ``DEFINES``, "exclusion" / "not cover" → ``EXCLUDES``,
   narrowed to the concepts the question names (with their subclasses). ``MENTIONS`` is never
   used (about 45% precise). For a version diff, the changed clauses of both versions are
   pinned, filtered by ``EXCLUDES`` when the question asks about exclusions.
3. **No scope → fallback (decision 3a).** The question is answered exactly like the baseline.

Without a relation word nothing is pinned: "What waiting period applies?" finds clause 4.1
("90 days") by similarity inside the scope; pinning ``DEFINES WaitingPeriod`` would have put
the definition clause 2.3 first.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from insuregraph.extraction.rules import concept_terms, find_terms
from insuregraph.graph.chunks import emb_property, search
from insuregraph.rag.entities import normalise
from insuregraph.rag.graph_context import GraphContext

RELATION_CUES = {
    "DEFINES": re.compile(r"\b(definitions?|defined|defines?)\b"),
    "EXCLUDES": re.compile(r"\b(exclusions?|excluded|excludes?|not covered|not cover)\b"),
}
# Concepts too general to narrow anything (every policy question names "policy").
GENERIC_CONCEPTS = frozenset({"Policy", "InsuranceProduct", "Customer", "Insured",
                              "Policyholder", "Claim", "Beneficiary", "Document"})  # fmt: skip


def relation_cues(question: str) -> tuple[str, ...]:
    text = normalise(question)
    return tuple(rel for rel, pattern in RELATION_CUES.items() if pattern.search(text))


def named_concepts(question: str, concept_names: list[str]) -> tuple[str, ...]:
    """Concepts named in the question (M11 term matching), minus the generic ones."""
    found = find_terms(question, concept_terms(concept_names))
    return tuple(sorted(c for c in found if c not in GENERIC_CONCEPTS))


def scoped_search_cypher(model: str) -> str:
    """Every chunk of the scoped versions, scored exactly against the question vector."""
    prop = emb_property(model)
    return (
        "MATCH (v:DocumentVersion) WHERE v.key IN $scope "
        "MATCH (v)-[:HAS_SECTION]->(:Section)-[:CONTAINS_CLAUSE]->(:Clause)"
        "<-[:FROM_CLAUSE]-(c:Chunk) "
        f"WITH c, vector.similarity.cosine(c.{prop}, $vector) AS score "
        "RETURN c.key AS key, c.doc_id AS doc_id, c.version AS version, "
        "c.clause_id AS clause_id, c.page_start AS page_start, c.page_end AS page_end, "
        "c.text AS text, score ORDER BY score DESC, key"
    )


CONCEPT_NAMES = "MATCH (k:Concept) RETURN k.name AS name ORDER BY name"
LINKED_CLAUSES = """
MATCH (v:DocumentVersion) WHERE v.key IN $scope
MATCH (v)-[:HAS_SECTION]->(:Section)-[:CONTAINS_CLAUSE]->(cl:Clause)-[r]->(k:Concept)
WHERE type(r) IN $relations
  AND (size($concepts) = 0
       OR EXISTS { (k)-[:SUBCLASS_OF*0..]->(t:Concept) WHERE t.name IN $concepts })
RETURN cl.key AS clause_key, type(r) AS relation, k.name AS concept
ORDER BY clause_key, relation, concept
"""


@dataclass
class HybridRetrieval:
    question: str
    mode: str  # "scoped" | "fallback"
    hits: list[dict[str, Any]]  # chunk hits, pins first; each has "source": graph | vector
    scope: list[str] = field(default_factory=list)
    pins: dict[str, str] = field(default_factory=dict)  # clause key → why it was pinned
    cues: tuple[str, ...] = ()
    concepts: tuple[str, ...] = ()


def _clause_key(hit: dict[str, Any]) -> str:
    return f"{hit['doc_id']}@{hit['version']}#{hit['clause_id']}"


def choose_pins(ctx: GraphContext, cues: tuple[str, ...],
                linked: list[dict[str, Any]]) -> dict[str, str]:  # fmt: skip
    """Clause key → reason. ``linked`` = clauses in scope linked by a cued relation."""
    by_clause: dict[str, list[str]] = {}
    for row in linked:
        by_clause.setdefault(row["clause_key"], []).append(f"{row['relation']} {row['concept']}")
    if ctx.diff:
        pins = {}
        for row in ctx.diff:
            keys = [k for k in (row["new_key"], row["old_key"]) if k]
            if "EXCLUDES" in cues and not any(k in by_clause for k in keys):
                continue  # changed, but not an exclusion
            for k in keys:
                pins[k] = f"{row['change']} between versions (SUPERSEDES)" + (
                    f"; {', '.join(by_clause[k])}" if k in by_clause else "")  # fmt: skip
        return pins
    return {k: "; ".join(reasons) for k, reasons in by_clause.items()}


def order_hits(hits: list[dict[str, Any]], pins: dict[str, str]) -> list[dict[str, Any]]:
    """Pinned clauses first (by score), then the rest (by score); stable and tagged."""
    pinned = [{**h, "source": "graph"} for h in hits if _clause_key(h) in pins]
    rest = [{**h, "source": "vector"} for h in hits if _clause_key(h) not in pins]
    return pinned + rest


def hybrid_retrieve(driver: Any, database: str, embedder: Any, ctx: GraphContext,
                    fetch: int = 20) -> HybridRetrieval:  # fmt: skip
    from neo4j import RoutingControl

    question = ctx.resolution.question
    if not ctx.scope:
        hits = search(driver, database, embedder, question, fetch)
        return HybridRetrieval(question, "fallback", [{**h, "source": "vector"} for h in hits])

    def rows(query: str, **params: Any) -> list[dict[str, Any]]:
        records, _, _ = driver.execute_query(
            query, parameters_=params, database_=database, routing_=RoutingControl.READ
        )
        return [dict(r) for r in records]

    vector = embedder.embed_query(question)
    hits = rows(scoped_search_cypher(embedder.model), scope=ctx.scope, vector=vector)
    cues = relation_cues(question)
    concepts: tuple[str, ...] = ()
    pins: dict[str, str] = {}
    if cues:
        concepts = named_concepts(question, [r["name"] for r in rows(CONCEPT_NAMES)])
        linked = rows(LINKED_CLAUSES, scope=ctx.scope, relations=list(cues),
                      concepts=[] if ctx.diff else list(concepts))  # fmt: skip
        pins = choose_pins(ctx, cues, linked)
    elif ctx.diff:
        pins = choose_pins(ctx, cues, [])
    ordered = order_hits(hits, pins)[:fetch]  # same chunk budget as the baseline
    return HybridRetrieval(question, "scoped", ordered, list(ctx.scope), pins, cues, concepts)
