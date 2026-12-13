"""What an extractor produces, shared by every extractor and by the scoring (Milestone 11).

A clause is identified by the same key as in M10: ``<doc_id>@<version>#<clause_id>``.

- **ConceptLink**: the clause DEFINES, EXCLUDES or MENTIONS a concept. Concepts come from a
  **closed vocabulary** (learner decision): the ontology classes and the ``proposed:`` concepts
  the corpus gold uses.
- **ProductLink**: the clause applies to a product (``PR_DIS_OWN`` …).
- **ReviewItem**: something an extractor or resolver will not decide on its own (project rule:
  no silent best guess). ``other`` = a concept outside the vocabulary; ``ambiguous`` = more than
  one plausible candidate; ``low_confidence`` = one candidate, too weak to accept.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

Relation = Literal["DEFINES", "EXCLUDES", "MENTIONS"]
ReviewKind = Literal["other", "ambiguous", "low_confidence"]
REVIEW_KINDS: tuple[ReviewKind, ...] = ("other", "ambiguous", "low_confidence")


def clause_key(doc_id: str, version: int | str, clause_id: str) -> str:
    return f"{doc_id}@{int(version)}#{clause_id}"


@dataclass(frozen=True, order=True)
class ConceptLink:
    clause: str
    concept: str
    relation: str


@dataclass(frozen=True, order=True)
class ProductLink:
    clause: str
    product_id: str


@dataclass(frozen=True)
class ReviewItem:
    clause: str
    kind: ReviewKind
    value: str  # the mention or proposed concept
    reason: str
    candidates: tuple[str, ...] = ()
    confidence: float | None = None


@dataclass
class Extraction:
    concepts: set[ConceptLink] = field(default_factory=set)
    products: set[ProductLink] = field(default_factory=set)
    review: list[ReviewItem] = field(default_factory=list)


def save_extraction(extraction: Extraction, path: Path, method: str) -> None:
    """Write an extraction as sorted JSON, so the next step (resolution) can read it without
    re-running the extractor (the LLM takes minutes)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "method": method,
        "concepts": [asdict(link) for link in sorted(extraction.concepts)],
        "products": [asdict(link) for link in sorted(extraction.products)],
        "review": [asdict(item) for item in extraction.review],
    }
    path.write_text(json.dumps(payload, indent=1) + "\n", encoding="utf-8")


def load_extraction(path: Path) -> Extraction:
    data = json.loads(path.read_text(encoding="utf-8"))
    return Extraction(
        concepts={ConceptLink(**d) for d in data["concepts"]},
        products={ProductLink(**d) for d in data["products"]},
        review=[ReviewItem(**{**d, "candidates": tuple(d["candidates"])}) for d in data["review"]],
    )
