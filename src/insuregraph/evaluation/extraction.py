"""Gold annotations and scoring for clause extraction (Milestone 11).

The gold was written in M7 (``corpus/gold``) and validated by ``corpus validate``:

- ``clause_concepts.csv``: clause → concept with a relation (DEFINES, EXCLUDES, MENTIONS);
- ``clause_products.csv``: clause → product, **only for documents covering several products**
  (DD, CG). A single-product document applies to its product for every clause, so those links
  are implicit and added here from the catalog;
- ``unannotated.csv``: administrative clauses with no concept, each with its reason. A concept
  link predicted there is a false positive, also counted on its own.

Every extractor (rules, LLM) is scored the same way:

- **strict**: (clause, concept, relation) must all match;
- **any relation**: (clause, concept), relation ignored, to separate "found the concept" from
  "classified the relation";
- per relation and per concept breakdowns;
- products overall and on the multi-product documents only (the non-trivial part).
"""

from __future__ import annotations

import csv
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from insuregraph.corpus.source import read_source
from insuregraph.extraction.model import (
    REVIEW_KINDS,
    ConceptLink,
    Extraction,
    ProductLink,
    clause_key,
)

RELATIONS = ("DEFINES", "EXCLUDES", "MENTIONS")


@dataclass
class Gold:
    clauses: dict[str, str]  # clause key -> clause text
    concepts: set[ConceptLink]
    products: set[ProductLink]
    unannotated: set[str]
    multi_product_clauses: set[str]  # clauses of documents that cover several products
    vocabulary: frozenset[str]  # the closed concept vocabulary
    clause_products: dict[str, tuple[str, ...]] = field(default_factory=dict)  # doc's products


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def load_gold(corpus: Path) -> Gold:
    """The gold annotations, with implicit single-product links made explicit."""
    clauses: dict[str, str] = {}
    products: set[ProductLink] = set()
    multi: set[str] = set()
    doc_products: dict[str, tuple[str, ...]] = {}
    for entry in _read(corpus / "catalog.csv"):
        prods = tuple(p for p in entry["products"].split("|") if p)
        doc = read_source(corpus / entry["source"])
        for c in doc.clauses:
            key = clause_key(entry["doc_id"], entry["version"], c.clause_id)
            clauses[key] = c.text
            doc_products[key] = prods
            if len(prods) == 1:
                products.add(ProductLink(key, prods[0]))  # implicit
            else:
                multi.add(key)
    gold_dir = corpus / "gold"
    concepts = {
        ConceptLink(clause_key(r["doc_id"], r["version"], r["clause_id"]), r["concept"],
                    r["relation"])
        for r in _read(gold_dir / "clause_concepts.csv")
    }  # fmt: skip
    products |= {
        ProductLink(clause_key(r["doc_id"], r["version"], r["clause_id"]), r["product_id"])
        for r in _read(gold_dir / "clause_products.csv")
    }
    unannotated = {
        clause_key(r["doc_id"], r["version"], r["clause_id"])
        for r in _read(gold_dir / "unannotated.csv")
    }
    return Gold(
        clauses=clauses, concepts=concepts, products=products, unannotated=unannotated,
        multi_product_clauses=multi, vocabulary=frozenset(link.concept for link in concepts),
        clause_products=doc_products,
    )  # fmt: skip


def restrict(gold: Gold, keys: set[str]) -> Gold:
    """The gold for a subset of clauses (a partial run with ``--limit``), so recall isn't
    counted against clauses the extractor never saw."""
    return Gold(
        clauses={k: t for k, t in gold.clauses.items() if k in keys},
        concepts={lk for lk in gold.concepts if lk.clause in keys},
        products={lk for lk in gold.products if lk.clause in keys},
        unannotated=gold.unannotated & keys,
        multi_product_clauses=gold.multi_product_clauses & keys,
        vocabulary=gold.vocabulary,
        clause_products={k: p for k, p in gold.clause_products.items() if k in keys},
    )


@dataclass(frozen=True)
class PRF:
    tp: int
    fp: int
    fn: int

    @property
    def precision(self) -> float | None:
        """None when nothing was predicted: precision is undefined, not zero."""
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else None

    @property
    def recall(self) -> float:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else 0.0

    @property
    def f1(self) -> float | None:
        p, r = self.precision, self.recall
        if p is None or p + r == 0:
            return None if p is None else 0.0
        return 2 * p * r / (p + r)


def prf(predicted: set, gold: set) -> PRF:
    return PRF(tp=len(predicted & gold), fp=len(predicted - gold), fn=len(gold - predicted))


@dataclass
class ExtractionScore:
    concepts_strict: PRF
    concepts_any_relation: PRF
    per_relation: dict[str, PRF]
    per_concept: dict[str, PRF]
    products: PRF
    products_multi: PRF
    links_on_unannotated: int
    out_of_vocabulary: list[str]
    review_by_kind: dict[str, int]


def score_extraction(pred: Extraction, gold: Gold) -> ExtractionScore:
    def pairs(links: set[ConceptLink]) -> set[tuple[str, str]]:
        return {(link.clause, link.concept) for link in links}

    def multi(links: set[ProductLink]) -> set[ProductLink]:
        return {link for link in links if link.clause in gold.multi_product_clauses}

    concepts = sorted(gold.vocabulary | {link.concept for link in pred.concepts})
    kinds = Counter(item.kind for item in pred.review)
    return ExtractionScore(
        concepts_strict=prf(pred.concepts, gold.concepts),
        concepts_any_relation=prf(pairs(pred.concepts), pairs(gold.concepts)),
        per_relation={
            rel: prf(
                {lk for lk in pred.concepts if lk.relation == rel},
                {lk for lk in gold.concepts if lk.relation == rel},
            )
            for rel in RELATIONS
        },  # fmt: skip
        per_concept={
            c: prf(
                {lk for lk in pred.concepts if lk.concept == c},
                {lk for lk in gold.concepts if lk.concept == c},
            )
            for c in concepts
        },  # fmt: skip
        products=prf(pred.products, gold.products),
        products_multi=prf(multi(pred.products), multi(gold.products)),
        links_on_unannotated=sum(1 for lk in pred.concepts if lk.clause in gold.unannotated),
        out_of_vocabulary=sorted({lk.concept for lk in pred.concepts} - gold.vocabulary),
        review_by_kind={k: kinds.get(k, 0) for k in REVIEW_KINDS},
    )


def _f(value: float | None) -> str:
    return "—" if value is None else f"{value:.3f}"


def _row(label: str, m: PRF) -> str:
    return (f"| {label} | {_f(m.precision)} | {_f(m.recall)} | {_f(m.f1)} | {m.tp} | {m.fp} | "
            f"{m.fn} |")  # fmt: skip


MAX_LISTED = 40


def render_extraction_report(pred: Extraction, gold: Gold, method: str) -> str:
    """Summary, breakdowns, and the missed and extra links so the errors can be read."""
    s = score_extraction(pred, gold)
    head = "| View | Precision | Recall | F1 | TP | FP | FN |\n|---|---:|---:|---:|---:|---:|---:|"
    support = Counter(link.concept for link in gold.concepts)
    missed = sorted(gold.concepts - pred.concepts)
    extra = sorted(pred.concepts - gold.concepts)

    def count(items: list[ConceptLink]) -> str:
        return f"{len(items)}, first {MAX_LISTED}" if len(items) > MAX_LISTED else str(len(items))

    lines = [
        f"# Extraction Evaluation: {method}",
        "",
        f"Generated by `insuregraph extract --method {method} --report …`. Gold: "
        f"{len(gold.clauses)} clauses ({len(gold.unannotated)} administrative), "
        f"{len(gold.concepts)} concept links over a {len(gold.vocabulary)}-concept closed "
        f"vocabulary, {len(gold.products)} product links "
        f"({len(gold.multi_product_clauses)} clauses in shared documents).",
        "",
        "## Summary",
        "",
        head,
        _row("Concepts, strict (clause + concept + relation)", s.concepts_strict),
        _row("Concepts, any relation (clause + concept)", s.concepts_any_relation),
        _row("Products, all clauses", s.products),
        _row("Products, shared documents only", s.products_multi),
        "",
        f"- Links predicted on administrative clauses: {s.links_on_unannotated}",
        f"- Concepts outside the vocabulary: {len(s.out_of_vocabulary)}"
        + (f" ({', '.join(s.out_of_vocabulary)})" if s.out_of_vocabulary else ""),
        "- Review items: " + ", ".join(f"{k} {n}" for k, n in s.review_by_kind.items()),
        "",
        "## By relation",
        "",
        head,
        *(_row(rel, m) for rel, m in s.per_relation.items()),
        "",
        "## By concept (strict; most gold links first)",
        "",
        head.replace("View", "Concept"),
        *(
            _row(c, s.per_concept[c]) for c in sorted(s.per_concept, key=lambda c: (-support[c], c))
        ),  # fmt: skip
        "",
        f"## Missed gold links ({count(missed)})",
        "",
        *(f"- `{lk.clause}` {lk.concept} {lk.relation}" for lk in missed[:MAX_LISTED]),
        "",
        f"## Extra links, not in the gold ({count(extra)})",
        "",
        *(f"- `{lk.clause}` {lk.concept} {lk.relation}" for lk in extra[:MAX_LISTED]),
    ]
    if pred.review:
        lines += ["", "## Review list", "", "| Clause | Kind | Value | Reason | Candidates |",
                  "|---|---|---|---|---|"]  # fmt: skip
        lines += [f"| `{r.clause}` | {r.kind} | {r.value} | {r.reason} | "
                  f"{', '.join(r.candidates) or '—'} |" for r in pred.review]  # fmt: skip
    return "\n".join(lines) + "\n"


MAX_REVIEW_LISTED = 60


def render_resolution_report(resolution, gold: Gold, methods: tuple[str, ...]) -> str:
    """Accepted links scored on the gold, the IRIs they resolve to, and the review list."""
    from insuregraph.extraction.resolve import rank_review, review_yield

    s = score_extraction(resolution.accepted(), gold)
    head = "| View | Precision | Recall | F1 | TP | FP | FN |\n|---|---:|---:|---:|---:|---:|---:|"
    by_concept: dict[str, list] = {}
    for c in resolution.concepts:
        by_concept.setdefault(c.concept, []).append(c)
    kinds = Counter(r.kind for r in resolution.review)
    yld = review_yield(resolution.review, gold.concepts)
    review = rank_review(resolution.review)
    low = [r for r in review if r.kind == "low_confidence"]
    low_groups: dict[str, Counter] = {}
    for r in low:
        low_groups.setdefault(r.value, Counter())[r.reason] += 1
    lines = [
        f"# Extraction Resolution: {' + '.join(methods)}",
        "",
        "Generated by `insuregraph resolve`. A link is **accepted** only when every method "
        "produced exactly it (confidence = share of methods that agree; 1.0 here). A relation "
        "disagreement is **ambiguous**, a link from only some methods is **low_confidence**; "
        "both go to the review list, never into the graph. Proposed concepts get **no IRI** "
        "until the ontology extension is approved.",
        "",
        "## Accepted links",
        "",
        head,
        _row("Concepts, strict (clause + concept + relation)", s.concepts_strict),
        _row("Concepts, any relation (clause + concept)", s.concepts_any_relation),
        _row("Products, all clauses", s.products),
        _row("Products, shared documents only", s.products_multi),
        "",
        f"- Accepted concept links: {len(resolution.concepts)} "
        f"({sum(c.status == 'ontology' for c in resolution.concepts)} to ontology classes, "
        f"{sum(c.status == 'proposed' for c in resolution.concepts)} to proposed concepts)",
        f"- Accepted product links: {len(resolution.products)}",
        f"- Links accepted on administrative clauses: {s.links_on_unannotated}",
        "",
        "## Review yield (would a reviewer find the gold answer?)",
        "",
        "| Kind | Items | Concept in gold | Gold relation offered |",
        "|---|---:|---:|---:|",
        *(
            f"| {k} | {v['items']} | {v['concept_in_gold']} | {v['gold_relation_offered']} |"
            for k, v in yld.items()
        ),  # fmt: skip
        "",
        "Product review items are not counted here.",
        "",
        "## Resolved IRIs",
        "",
        "| Concept | Status | IRI | Accepted links |",
        "|---|---|---|---:|",
        *(
            f"| {c} | {links[0].status} | {f'`{links[0].iri}`' if links[0].iri else '— (not yet)'}"
            f" | {len(links)} |"
            for c, links in sorted(by_concept.items())
        ),  # fmt: skip
        "",
        "## Review list",
        "",
        "By kind: " + (", ".join(f"{k} {kinds[k]}" for k in sorted(kinds)) or "none") + ". "
        "Ranked: ambiguous first, then low-confidence grouped by concept (biggest group first).",
        "",
    ]
    if low_groups:
        lines += ["### Low-confidence items by concept", "",
                  "| Value | Items | Sources |", "|---|---:|---|"]  # fmt: skip
        ordered = sorted(low_groups.items(), key=lambda kv: (-sum(kv[1].values()), kv[0]))
        for v, c in ordered:
            sources = ", ".join(f"{why} {n}" for why, n in sorted(c.items()))
            lines.append(f"| {v} | {sum(c.values())} | {sources} |")
        lines += ["", "### Items", ""]
    if review:
        shown = review[:MAX_REVIEW_LISTED]
        if len(review) > len(shown):
            lines += [f"First {len(shown)} of {len(review)} (full list in the `--out` JSON).", ""]
        lines += ["| Clause | Kind | Value | Candidates | Confidence | Reason |",
                  "|---|---|---|---|---:|---|"]  # fmt: skip
        lines += [f"| `{r.clause}` | {r.kind} | {r.value} | {', '.join(r.candidates) or '—'} | "
                  f"{'—' if r.confidence is None else f'{r.confidence:.2f}'} | {r.reason} |"
                  for r in shown]  # fmt: skip
    return "\n".join(lines) + "\n"
