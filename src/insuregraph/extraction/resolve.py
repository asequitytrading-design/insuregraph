"""Resolution: extracted links → ontology and graph IRIs, with confidence (Milestone 11, step 4).

Several extractions of the same clauses (rules and LLM) are combined. **Confidence is
agreement**: the share of methods that produced exactly this link. It is not a probability,
and it is only as good as the methods are independent.

- Every method gives the same (clause, concept, relation) → **accepted**, confidence 1.0.
- Every method finds the concept but they disagree on the relation → **ambiguous** review item;
  its candidates are the relations offered, and nothing is accepted.
- Only some methods find it → **low_confidence** review item.

Accepted concepts are resolved to IRIs (a ``proposed:X`` saved before ontology 1.2.0 is read as
``X`` once the ontology has ``X``):
- an ontology class → its class IRI (status ``ontology``);
- ``proposed:<Name>`` → **no IRI** (status ``proposed``). The M2 mapping rule forbids invented
  IRIs; the name waits for the approved ontology extension;
- anything else → an ``other`` review item.
Products resolve to their graph nodes (``data/product/<id>``) if the dataset has them.
Project rule: no silent best guess. Anything not accepted is in the review list.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

from insuregraph.extraction.model import ConceptLink, Extraction, ProductLink, ReviewItem
from insuregraph.rdf.builder import individual

PROPOSED = "proposed:"
Status = Literal["ontology", "proposed"]


@dataclass(frozen=True)
class ResolvedConcept:
    clause: str
    concept: str
    relation: str
    iri: str | None  # None for a proposed concept: not in the ontology yet
    status: Status
    confidence: float
    sources: tuple[str, ...]


@dataclass(frozen=True)
class ResolvedProduct:
    clause: str
    product_id: str
    iri: str
    confidence: float
    sources: tuple[str, ...]


@dataclass
class Resolution:
    concepts: list[ResolvedConcept] = field(default_factory=list)
    products: list[ResolvedProduct] = field(default_factory=list)
    review: list[ReviewItem] = field(default_factory=list)

    def accepted(self) -> Extraction:
        """The accepted links as an Extraction, so they can be scored like any extractor."""
        return Extraction(
            {ConceptLink(c.clause, c.concept, c.relation) for c in self.concepts},
            {ProductLink(p.clause, p.product_id) for p in self.products},
            list(self.review),
        )


def _concept_iri(concept: str, classes: Mapping[str, str]) -> tuple[str | None, Status] | None:
    if concept.startswith(PROPOSED):
        return None, "proposed"
    if concept in classes:
        return classes[concept], "ontology"
    return None


def resolve(
    extractions: Mapping[str, Extraction],
    ontology_classes: Mapping[str, str],
    product_ids: Iterable[str],
) -> Resolution:
    """Combine extractions by method name (e.g. {"llm": …, "rules": …})."""
    methods = sorted(extractions)
    n = len(methods)
    known_products = set(product_ids)
    result = Resolution()

    # concepts: (clause, concept) -> relation -> methods
    support: dict[tuple[str, str], dict[str, list[str]]] = {}

    def name(concept: str) -> str:  # "proposed:X" saved before X joined the ontology → "X"
        bare = concept.removeprefix(PROPOSED)
        return bare if bare in ontology_classes else concept

    for m in methods:
        for link in extractions[m].concepts:
            key = (link.clause, name(link.concept))
            support.setdefault(key, {}).setdefault(link.relation, [])
            support[key][link.relation].append(m)
    for (clause, concept), by_rel in sorted(support.items()):
        finders = sorted({m for ms in by_rel.values() for m in ms})
        unanimous = [rel for rel, ms in by_rel.items() if len(ms) == n]
        if unanimous:
            target = _concept_iri(concept, ontology_classes)
            if target is None:
                why = "neither an ontology class nor proposed"
                result.review.append(ReviewItem(clause, "other", concept, why))
                continue
            iri, status = target
            result.concepts.append(ResolvedConcept(clause, concept, unanimous[0], iri, status,
                                                   1.0, tuple(methods)))  # fmt: skip
        elif len(finders) == n:
            said = "; ".join(f"{m} {rel}" for rel, ms in sorted(by_rel.items()) for m in sorted(ms))
            result.review.append(ReviewItem(
                clause, "ambiguous", concept, f"relation: {said}", tuple(sorted(by_rel)),
                max(len(ms) for ms in by_rel.values()) / n,
            ))  # fmt: skip
        else:
            result.review.append(ReviewItem(
                clause, "low_confidence", concept, f"only {', '.join(finders)}",
                tuple(sorted(by_rel)), len(finders) / n,
            ))  # fmt: skip

    # products: (clause, product) -> methods
    found: dict[tuple[str, str], list[str]] = {}
    for m in methods:
        for p in extractions[m].products:
            found.setdefault((p.clause, p.product_id), []).append(m)
    for (clause, pid), ms in sorted(found.items()):
        if pid not in known_products:
            result.review.append(ReviewItem(clause, "other", pid, "product not in the dataset"))
        elif len(ms) == n:
            result.products.append(ResolvedProduct(clause, pid, str(individual("products", pid)),
                                                   1.0, tuple(methods)))  # fmt: skip
        else:
            result.review.append(ReviewItem(clause, "low_confidence", pid,
                                            f"product only from {', '.join(ms)}", (pid,),
                                            len(ms) / n))  # fmt: skip

    for m in methods:  # the extractors' own review items (e.g. "other" concepts)
        result.review += [r for r in extractions[m].review if r not in result.review]
    result.review = rank_review(result.review)
    return result


KIND_ORDER = {"ambiguous": 0, "low_confidence": 1, "other": 2}


def rank_review(review: Iterable[ReviewItem]) -> list[ReviewItem]:
    """The order a reviewer works in (learner decision, 2026-12-13: rank, drop nothing).

    Ambiguous items first: the concept is usually right and only the relation is open.
    Then low-confidence items grouped by concept, the biggest group first, so a reviewer can
    dismiss a common word ("Insured" × 27) in one pass. Then everything else.
    """
    items = list(review)
    group = Counter(r.value for r in items if r.kind == "low_confidence")
    return sorted(items, key=lambda r: (KIND_ORDER.get(r.kind, 3), -group[r.value]
                                        if r.kind == "low_confidence" else 0,
                                        r.value, r.clause))  # fmt: skip


def review_yield(review: Iterable[ReviewItem], gold: set[ConceptLink]) -> dict[str, dict[str, int]]:
    """How useful the concept review items are: is the concept in the gold for that clause, and
    is the gold relation among the candidates a reviewer is offered?"""
    gold_rel = {(g.clause, g.concept): g.relation for g in gold}
    out: dict[str, dict[str, int]] = {}
    for kind in ("ambiguous", "low_confidence"):
        items = [r for r in review if r.kind == kind and not r.value.startswith("PR_")]
        hits = [gold_rel.get((r.clause, r.value)) for r in items]
        out[kind] = {
            "items": len(items),
            "concept_in_gold": sum(h is not None for h in hits),
            "gold_relation_offered": sum(h is not None and h in r.candidates
                                         for h, r in zip(hits, items, strict=True)),
        }  # fmt: skip
    return out


def save_resolution(resolution: Resolution, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "concepts": [asdict(c) for c in resolution.concepts],
        "products": [asdict(p) for p in resolution.products],
        "review": [asdict(r) for r in resolution.review],
    }
    path.write_text(json.dumps(payload, indent=1) + "\n", encoding="utf-8")
