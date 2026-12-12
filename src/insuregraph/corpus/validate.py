"""Validate the synthetic corpus: catalog, sources, gold annotations, effective-date coverage.

Everything that later milestones score against is checked here, so a broken ground truth is
caught before any parser or model is blamed:

- catalog rows are well formed; versions of one document neither overlap nor leave gaps
  (ADR-0002); products exist;
- every source file matches its catalog row and follows the authoring rules in
  ``corpus/README.md`` (sections, clause IDs and numbering, all content inside clauses,
  resolvable cross-references, ``synthetic: true``);
- gold links point at existing clauses of that version; concepts exist in the ontology or are
  honestly ``proposed:`` (and then must NOT exist); multi-product documents have a product for
  every clause;
- coverage: every product with policies has a policy wording, and every policy issue date falls
  in exactly one wording version.
"""

from __future__ import annotations

import csv
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from insuregraph.corpus.source import SourceDocument, read_source
from insuregraph.domain.types import parse_iso_date

DEFAULT_CORPUS = Path("corpus")
DOC_TYPES = frozenset({"policy_wording", "disability_definitions", "claim_guidelines", "brochure"})
RELATIONS = frozenset({"DEFINES", "MENTIONS", "EXCLUDES"})
CATALOG_COLUMNS = (
    "doc_id", "version", "doc_type", "title", "products", "effective_from", "effective_to",
    "source",
)  # fmt: skip


@dataclass(frozen=True)
class CatalogEntry:
    doc_id: str
    version: int
    doc_type: str
    title: str
    products: tuple[str, ...]
    effective_from: date
    effective_to: date | None
    source: str

    def in_force(self, on: date) -> bool:
        return self.effective_from <= on and (self.effective_to is None or on <= self.effective_to)


@dataclass
class CorpusReport:
    entries: list[CatalogEntry] = field(default_factory=list)
    documents: dict[tuple[str, int], SourceDocument] = field(default_factory=dict)
    gold_concepts: int = 0
    gold_products: int = 0
    coverage: dict[str, Counter] = field(default_factory=dict)  # product -> version -> policies
    problems: list[str] = field(default_factory=list)
    question_counts: tuple[int, int] = (0, 0)  # (questions, cases), set by the CLI

    @property
    def ok(self) -> bool:
        return not self.problems


def _rows(path: Path, columns: tuple[str, ...], problems: list[str]) -> list[dict[str, str]]:
    if not path.is_file():
        problems.append(f"{path}: missing")
        return []
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        if tuple(reader.fieldnames or ()) != columns:
            problems.append(f"{path}: header must be {','.join(columns)}")
            return []
        return list(reader)


def read_catalog(corpus: Path, products: set[str], problems: list[str]) -> list[CatalogEntry]:
    entries = []
    for i, r in enumerate(_rows(corpus / "catalog.csv", CATALOG_COLUMNS, problems), start=2):
        where = f"catalog.csv:{i} {r.get('doc_id')} v{r.get('version')}"
        start, end = parse_iso_date(r["effective_from"]), r["effective_to"]
        end_date = parse_iso_date(end) if end else None
        prods = tuple(p for p in r["products"].split("|") if p)
        if not r["version"].isdigit() or int(r["version"]) < 1:
            problems.append(f"{where}: version must be a positive integer")
            continue
        if r["doc_type"] not in DOC_TYPES:
            problems.append(f"{where}: doc_type {r['doc_type']!r} not in {sorted(DOC_TYPES)}")
        if start is None or (end and end_date is None):
            problems.append(f"{where}: effective dates must be ISO YYYY-MM-DD")
            continue
        if end_date is not None and end_date < start:
            problems.append(f"{where}: effective_to before effective_from")
        unknown = [p for p in prods if p not in products]
        if not prods or unknown:
            problems.append(f"{where}: products {unknown or '(none)'} not in products.csv")
        expected_source = f"source/{r['doc_id']}/v{r['version']}.md"
        if r["source"] != expected_source:
            problems.append(f"{where}: source must be {expected_source}")
        entries.append(
            CatalogEntry(
                r["doc_id"],
                int(r["version"]),
                r["doc_type"],
                r["title"],
                prods,
                start,
                end_date,
                r["source"],
            )  # fmt: skip
        )
    seen = Counter((e.doc_id, e.version) for e in entries)
    problems += [f"catalog.csv: {d} v{v} listed {n} times" for (d, v), n in seen.items() if n > 1]
    _check_versions(entries, problems)
    return entries


def _check_versions(entries: list[CatalogEntry], problems: list[str]) -> None:
    for doc_id in sorted({e.doc_id for e in entries}):
        versions = sorted((e for e in entries if e.doc_id == doc_id), key=lambda e: e.version)
        if [e.version for e in versions] != list(range(1, len(versions) + 1)):
            problems.append(f"{doc_id}: versions must be 1..n, got {[e.version for e in versions]}")
        for prev, nxt in zip(versions, versions[1:], strict=False):
            if prev.effective_to is None:
                problems.append(
                    f"{doc_id}: v{prev.version} is open-ended but v{nxt.version} exists"
                )
            elif nxt.effective_from != prev.effective_to + timedelta(days=1):
                problems.append(
                    f"{doc_id}: v{nxt.version} must start the day after v{prev.version} ends "
                    f"({prev.effective_to + timedelta(days=1)}), not {nxt.effective_from}"
                )
            if prev.doc_type != nxt.doc_type or prev.products != nxt.products:
                problems.append(f"{doc_id}: doc_type/products must not change between versions")


def _check_source(entry: CatalogEntry, doc: SourceDocument, problems: list[str]) -> None:
    where = f"{entry.source}"
    problems += [f"{where}: {p}" for p in doc.problems]
    meta = doc.meta
    expected = {"doc_id": entry.doc_id, "version": str(entry.version), "doc_type": entry.doc_type,
                "title": entry.title}  # fmt: skip
    for key, value in expected.items():
        if str(meta.get(key, "")) != value:
            problems.append(f"{where}: front matter {key}={meta.get(key)!r}, catalog has {value!r}")
    if meta.get("synthetic") is not True:
        problems.append(f"{where}: front matter must declare synthetic: true")
    numbers = [s.number for s in doc.sections]
    if numbers != list(range(1, len(numbers) + 1)):
        problems.append(f"{where}: sections must be numbered 1..n, got {numbers}")
    ids = Counter(c.clause_id for c in doc.clauses)
    problems += [f"{where}: clause id {cid} used {n} times" for cid, n in ids.items() if n > 1]
    for s in doc.sections:
        clauses = [c for c in doc.clauses if c.section == s.number]
        if not clauses:
            problems.append(f"{where}: section {s.number} has no clauses")
        for i, c in enumerate(clauses, start=1):
            expected_number = f"{s.number}.{i}"
            if c.number != expected_number or c.clause_id != f"{entry.doc_id}-{expected_number}":
                problems.append(
                    f"{where}: clause {c.clause_id} ({c.number}) should be "
                    f"{entry.doc_id}-{expected_number}"
                )


def _check_links(docs: dict[tuple[str, int], SourceDocument], problems: list[str]) -> None:
    targets = {c.clause_id for d in docs.values() for c in d.clauses}
    targets |= {s.section_id for d in docs.values() for s in d.sections}
    for (doc_id, version), d in sorted(docs.items()):
        for c in d.clauses:
            for link in c.links:
                if link not in targets:
                    problems.append(f"{doc_id} v{version} {c.clause_id}: broken link #{link}")


Docs = dict[tuple[str, int], SourceDocument]


def _check_gold(corpus: Path, entries: list[CatalogEntry], docs: Docs,
                ontology_kinds: dict[str, str], report: CorpusReport) -> None:  # fmt: skip
    problems = report.problems
    by_key = {(e.doc_id, e.version): e for e in entries}

    def clause_ok(where: str, r: dict[str, str]) -> bool:
        key = (r["doc_id"], int(r["version"])) if r["version"].isdigit() else None
        if key not in docs:
            problems.append(f"{where}: no document {r['doc_id']} v{r['version']}")
            return False
        if docs[key].clause(r["clause_id"]) is None:
            problems.append(f"{where}: no clause {r['clause_id']} in {r['doc_id']} v{r['version']}")
            return False
        return True

    rows = _rows(corpus / "gold" / "clause_concepts.csv",
                 ("doc_id", "version", "clause_id", "concept", "relation"), problems)  # fmt: skip
    report.gold_concepts = len(rows)
    for i, r in enumerate(rows, start=2):
        where = f"gold/clause_concepts.csv:{i}"
        clause_ok(where, r)
        if r["relation"] not in RELATIONS:
            problems.append(f"{where}: relation {r['relation']!r} not in {sorted(RELATIONS)}")
        concept = r["concept"]
        if concept.startswith("proposed:"):
            if concept.removeprefix("proposed:") in ontology_kinds:
                problems.append(f"{where}: {concept} exists in the ontology; drop 'proposed:'")
        elif ontology_kinds.get(concept) != "class":
            problems.append(f"{where}: {concept} is not an ontology class (use proposed:{concept})")
    dupes = Counter(tuple(r.values()) for r in rows)
    problems += [f"gold/clause_concepts.csv: duplicate row {k}" for k, n in dupes.items() if n > 1]
    annotated = {(r["doc_id"], r["version"], r["clause_id"]) for r in rows}

    # Completeness: every clause has a concept link, or is listed (with a reason) as
    # deliberately unannotated — never both, never neither.
    skipped_rows = _rows(corpus / "gold" / "unannotated.csv",
                         ("doc_id", "version", "clause_id", "reason"), problems)  # fmt: skip
    skipped = set()
    for i, r in enumerate(skipped_rows, start=2):
        where = f"gold/unannotated.csv:{i}"
        if clause_ok(where, r):
            key = (r["doc_id"], r["version"], r["clause_id"])
            skipped.add(key)
            if not r["reason"].strip():
                problems.append(f"{where}: a reason is required")
            if key in annotated:
                problems.append(f"{where}: {r['clause_id']} has concept links; remove it here")
    for (doc_id, version), doc in sorted(docs.items()):
        for c in doc.clauses:
            key = (doc_id, str(version), c.clause_id)
            if key not in annotated and key not in skipped:
                problems.append(
                    f"{doc_id} v{version} {c.clause_id}: no concept link and not in "
                    "gold/unannotated.csv"
                )

    rows = _rows(corpus / "gold" / "clause_products.csv",
                 ("doc_id", "version", "clause_id", "product_id"), problems)  # fmt: skip
    report.gold_products = len(rows)
    linked: dict[tuple[str, int], set[str]] = {}
    for i, r in enumerate(rows, start=2):
        where = f"gold/clause_products.csv:{i}"
        if not clause_ok(where, r):
            continue
        entry = by_key[(r["doc_id"], int(r["version"]))]
        if len(entry.products) < 2:
            problems.append(f"{where}: {entry.doc_id} has one product; links are implicit")
        elif r["product_id"] not in entry.products:
            problems.append(f"{where}: {r['product_id']} is not a product of {entry.doc_id}")
        linked.setdefault((entry.doc_id, entry.version), set()).add(r["clause_id"])
    for e in entries:
        if len(e.products) > 1 and (e.doc_id, e.version) in docs:
            missing = {c.clause_id for c in docs[(e.doc_id, e.version)].clauses}
            missing -= linked.get((e.doc_id, e.version), set())
            if missing:
                problems.append(f"{e.doc_id} v{e.version}: clauses without a product link: "
                                f"{sorted(missing)}")  # fmt: skip


def _check_coverage(entries: list[CatalogEntry], issue_dates: list[tuple[str, date]],
                    report: CorpusReport) -> None:  # fmt: skip
    wordings = [e for e in entries if e.doc_type == "policy_wording"]
    covered = {p for e in wordings for p in e.products}
    for product in sorted({prod for prod, _ in issue_dates} - covered):
        report.problems.append(f"{product}: has policies but no policy_wording in the catalog")
    for product in sorted(covered):
        versions = [e for e in wordings if product in e.products]
        counts: Counter = Counter()
        for prod, issued in issue_dates:
            if prod != product:
                continue
            in_force = [e for e in versions if e.in_force(issued)]
            if len(in_force) != 1:
                report.problems.append(
                    f"{product}: policy issued {issued} is covered by {len(in_force)} wording "
                    "versions (expected exactly 1)"
                )
            else:
                counts[f"{in_force[0].doc_id} v{in_force[0].version}"] += 1
        report.coverage[product] = counts


def validate_corpus(corpus: Path, products: set[str], issue_dates: list[tuple[str, date]],
                    ontology_kinds: dict[str, str]) -> CorpusReport:  # fmt: skip
    report = CorpusReport()
    report.entries = read_catalog(corpus, products, report.problems)
    for e in report.entries:
        path = corpus / e.source
        if not path.is_file():
            report.problems.append(f"{e.source}: file missing")
            continue
        doc = read_source(path)
        report.documents[(e.doc_id, e.version)] = doc
        _check_source(e, doc, report.problems)
    listed = {(corpus / e.source).resolve() for e in report.entries}
    for path in sorted((corpus / "source").glob("*/*.md")):
        if path.resolve() not in listed:
            report.problems.append(f"{path.relative_to(corpus)}: not in catalog.csv")
    _check_links(report.documents, report.problems)
    _check_gold(corpus, report.entries, report.documents, ontology_kinds, report)
    _check_coverage(report.entries, issue_dates, report)
    return report
