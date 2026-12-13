"""Oracles for the link pack (``queries/links``, Milestone 12d).

Same idea as ``queries.oracle`` for the structured pack: the expected answer is computed in
Python, independently of Cypher, and ``run_pack`` compares it with the live graph. The inputs
are the offline rows the M12 loaders use (catalog derivation, resolution, ontology), so a match
means the graph holds exactly what was derived. It says nothing about whether the extraction is
right: that is measured against the gold in M11.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

Rows = list[dict[str, Any]]


@dataclass(frozen=True)
class LinkContext:
    insured: dict[str, str]  # policy_id → insured customer_id
    governs: dict[str, str]  # policy_id → governing version key, e.g. "PW-DIS-OWN@1"
    links: tuple[tuple[str, str, str], ...]  # (clause key, relation, concept IRI)
    names: dict[str, str]  # concept IRI → name
    parents: dict[str, tuple[str, ...]]  # concept IRI → direct domain superclasses


def _ancestors(ctx: LinkContext, iri: str) -> set[str]:
    seen, todo = set(), list(ctx.parents.get(iri, ()))
    while todo:
        p = todo.pop()
        if p not in seen:
            seen.add(p)
            todo.extend(ctx.parents.get(p, ()))
    return seen


def _roots(ctx: LinkContext, iri: str) -> set[str]:
    return {a for a in _ancestors(ctx, iri) | {iri} if not ctx.parents.get(a)}


def _governed_links(ctx: LinkContext, policy_id: str):
    version = ctx.governs[policy_id]
    for key, relation, iri in ctx.links:
        doc_version, _, clause_id = key.partition("#")
        if doc_version == version:
            yield version, clause_id, relation, iri


def lx_001(ctx: LinkContext, policy_id: str) -> Rows:
    rows = [
        {"customer_id": ctx.insured[policy_id], "version": version, "clause_id": clause_id,
         "relation": relation, "concept": ctx.names[iri], "root": ctx.names[root]}
        for version, clause_id, relation, iri in _governed_links(ctx, policy_id)
        for root in _roots(ctx, iri)
    ]  # fmt: skip
    return sorted(rows, key=lambda r: (r["clause_id"], r["relation"], r["concept"], r["root"]))


def lx_002(ctx: LinkContext, policy_id: str) -> Rows:
    target = next(i for i, n in ctx.names.items() if n == "DisabilityDefinition")
    rows = {
        (version, clause_id, ctx.names[iri])
        for version, clause_id, relation, iri in _governed_links(ctx, policy_id)
        if relation == "DEFINES" and target in _ancestors(ctx, iri)
    }
    return [{"version": v, "clause_id": c, "definition": d}
            for v, c, d in sorted(rows, key=lambda r: (r[1], r[2]))]  # fmt: skip


LINK_ORACLES: dict[str, Callable[..., Rows]] = {"LX-001": lx_001, "LX-002": lx_002}
