"""Query-time entity resolution for hybrid GraphRAG (Milestone 13a).

Before anything is retrieved, the question is read for the things the graph knows by name:

- **IDs** by pattern: ``POL00333``, ``CUST0001``, ``CLM00012``, ``PR_DIS_OWN``;
- **products** by name ("Whole Life") or, when the name is absent, by a product type that
  only one product has ("critical illness" → ``PR_CI_PLUS``; "disability" fits two products
  and is reported as ambiguous instead of guessed);
- **documents** by a kind word ("wording", "brochure", "claim guidelines") together with a
  resolved product ("the critical-illness wording" → ``PW-CI-PLUS``);
- **version numbers** ("between versions 1 and 2", "v2").

No language model: the rules are small, deterministic and tested, and a question either
resolves or it does not (then the system falls back to vector retrieval, decision 3a). Whether
an ID exists is checked later, against the graph, by ``graph_context``.

The lexicon (product names, types, document kinds) is read from the graph, so resolution uses
the same names as the data it resolves into.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

ID_PATTERNS = {
    "policy": re.compile(r"\bPOL\d{5}\b"),
    "customer": re.compile(r"\bCUST\d{4}\b"),
    "claim": re.compile(r"\bCLM\d{5}\b"),
    "product": re.compile(r"\bPR_[A-Z0-9_]*[A-Z0-9]\b"),
}
# Kind words → catalog doc_type. "definition(s)" is deliberately absent: "which disability
# definition applies" asks about a concept, not about the shared definitions document.
DOC_KINDS = (
    ("claim guidelines", "claim_guidelines"),
    ("claims guide", "claim_guidelines"),
    ("wording", "policy_wording"),
    ("brochure", "brochure"),
)
VERSION_PAIR = re.compile(r"\bversions?\s+(\d+)(?:\s*(?:and|to|vs\.?|,)\s*(\d+))?", re.I)
VERSION_SHORT = re.compile(r"\bv(\d+)\b", re.I)


def normalise(text: str) -> str:
    """Lower case; hyphens, underscores and punctuation become spaces; single spaces."""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.lower()).split())


def _contains(haystack: str, phrase: str) -> bool:
    return f" {phrase} " in f" {haystack} "


@dataclass(frozen=True)
class ProductEntry:
    product_id: str
    name: str
    product_type: str


@dataclass(frozen=True)
class DocumentEntry:
    doc_id: str
    doc_type: str
    products: tuple[str, ...]


@dataclass(frozen=True)
class Lexicon:
    products: tuple[ProductEntry, ...]
    documents: tuple[DocumentEntry, ...]


@dataclass(frozen=True)
class Resolution:
    question: str
    policies: tuple[str, ...] = ()
    customers: tuple[str, ...] = ()
    claims: tuple[str, ...] = ()
    products: tuple[str, ...] = ()
    documents: tuple[str, ...] = ()
    versions: tuple[int, ...] = ()
    notes: tuple[str, ...] = field(default=(), compare=False)  # how each entity was found

    @property
    def anchored(self) -> bool:
        """True when the graph has something to start from."""
        return bool(self.policies or self.customers or self.claims or self.products
                    or self.documents)  # fmt: skip


def _unique(values: list[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(values))


def resolve(question: str, lexicon: Lexicon) -> Resolution:
    ids = {kind: _unique(p.findall(question)) for kind, p in ID_PATTERNS.items()}
    notes = [f"{kind} {v}: ID pattern" for kind, vs in ids.items() for v in vs]
    text = normalise(question)

    known = {p.product_id for p in lexicon.products}
    products = [p for p in ids["product"] if p in known]
    notes += [f"product {p}: unknown ID, ignored" for p in ids["product"] if p not in known]
    for p in lexicon.products:
        if p.product_id not in products and _contains(text, normalise(p.name)):
            products.append(p.product_id)
            notes.append(f"product {p.product_id}: name '{p.name}'")
    if not products:
        by_type: dict[str, list[str]] = {}
        for p in lexicon.products:
            by_type.setdefault(p.product_type, []).append(p.product_id)
        for ptype, members in sorted(by_type.items()):
            if _contains(text, normalise(ptype)):
                if len(members) == 1:
                    products.append(members[0])
                    notes.append(f"product {members[0]}: the only {ptype} product")
                else:
                    notes.append(f"ambiguous: {ptype} fits {', '.join(sorted(members))}")

    documents: list[str] = []
    for word, doc_type in DOC_KINDS:
        if not _contains(text, word):
            continue
        of_kind = [d for d in lexicon.documents if d.doc_type == doc_type]
        matched = [d for d in of_kind if set(d.products) & set(products)]
        if not products and len(of_kind) == 1:
            matched = of_kind
        for d in matched:
            if d.doc_id not in documents:
                documents.append(d.doc_id)
                notes.append(f"document {d.doc_id}: '{word}' + {', '.join(d.products)}")
        if not matched:
            notes.append(f"'{word}' mentioned, but no single document of that kind matches")
        break  # "claim guidelines" must not also count as a bare kind word later

    versions: list[int] = []
    for m in VERSION_PAIR.finditer(question):
        versions += [int(g) for g in m.groups() if g]
    versions += [int(v) for v in VERSION_SHORT.findall(question)]
    return Resolution(
        question=question, policies=ids["policy"], customers=ids["customer"],
        claims=ids["claim"], products=_unique(products), documents=_unique(documents),
        versions=tuple(sorted(set(versions))), notes=tuple(notes),
    )  # fmt: skip


LEXICON_PRODUCTS = (
    "MATCH (p:Product) RETURN p.product_id AS product_id, p.product_name AS name, "
    "p.product_type AS product_type ORDER BY product_id"
)
LEXICON_DOCUMENTS = (
    "MATCH (d:Document)-[:HAS_VERSION]->(:DocumentVersion)-[:APPLIES_TO]->(p:Product) "
    "WITH d, collect(DISTINCT p.product_id) AS products "
    "RETURN d.doc_id AS doc_id, d.doc_type AS doc_type, products ORDER BY doc_id"
)


def load_lexicon(driver, database: str) -> Lexicon:
    from neo4j import RoutingControl

    def rows(query: str) -> list[dict]:
        records, _, _ = driver.execute_query(
            query, database_=database, routing_=RoutingControl.READ
        )
        return [dict(r) for r in records]

    return Lexicon(
        products=tuple(ProductEntry(**r) for r in rows(LEXICON_PRODUCTS)),
        documents=tuple(
            DocumentEntry(r["doc_id"], r["doc_type"], tuple(sorted(r["products"])))
            for r in rows(LEXICON_DOCUMENTS)
        ),  # fmt: skip
    )
