"""Score parsed documents against the authored source — ground truth by construction (M8a).

For each rendered file the parse is compared with the Markdown source it was rendered from:

- **metadata**: document ID, version, effective dates and title recovered from visible text;
- **sections / clauses**: recall and precision of (number, title) and of clause IDs;
- **clause text**: exact match of normalised prose (table text excluded) and mean similarity;
- **tables**: a table counts only if every cell matches, header row included; split PDF tables
  must have been merged;
- **pages** (PDF): every clause has a page range, and clauses spanning pages are listed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from difflib import SequenceMatcher

from insuregraph.corpus.source import Clause, SourceDocument
from insuregraph.corpus.validate import CatalogEntry
from insuregraph.documents.model import TRANSLATE, ParsedDocument, normalise


def _cell(text: str) -> str:
    return text.translate(TRANSLATE).strip()


def source_prose(clause: Clause) -> str:
    table_lines = {" | ".join(row) for t in clause.tables for row in t}
    return normalise(" ".join(x for x in clause.text.split("\n") if x not in table_lines))


@dataclass
class DocScore:
    doc_id: str
    version: int
    format: str
    metadata_ok: bool
    metadata_errors: list[str]
    sections_expected: int
    sections_found: int
    sections_matched: int
    clauses_expected: int
    clauses_found: int
    clauses_matched: int
    text_exact: int
    text_similarity: float  # mean over matched clauses
    tables_expected: int
    tables_matched: int
    page_problems: list[str] = field(default_factory=list)
    spanning: list[str] = field(default_factory=list)  # clause IDs on more than one page
    mismatched_text: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def perfect(self) -> bool:
        return (
            self.metadata_ok
            and self.sections_matched == self.sections_expected == self.sections_found
            and self.clauses_matched == self.clauses_expected == self.clauses_found
            and self.text_exact == self.clauses_expected
            and self.tables_matched == self.tables_expected
            and not self.page_problems
        )


def score_document(parsed: ParsedDocument, source: SourceDocument, entry: CatalogEntry) -> DocScore:
    errors = []
    for name, got, want in (
        ("doc_id", parsed.doc_id, entry.doc_id),
        ("version", parsed.version, entry.version),
        ("effective_from", parsed.effective_from, entry.effective_from),
        ("effective_to", parsed.effective_to, entry.effective_to),
        ("title", parsed.title, normalise(entry.title)),
    ):
        if got != want:
            errors.append(f"{name}: parsed {got!r}, expected {want!r}")

    want_sections = {(s.number, normalise(s.title)) for s in source.sections}
    got_sections = {(n, normalise(t)) for n, t in parsed.sections}
    want_clauses = {c.clause_id: c for c in source.clauses}
    got_clauses = {c.clause_id: c for c in parsed.clauses}
    matched = sorted(set(want_clauses) & set(got_clauses))

    exact, sims, mismatched = 0, [], []
    tables_expected = sum(len(c.tables) for c in source.clauses)
    tables_matched = 0
    for cid in matched:
        want, got = source_prose(want_clauses[cid]), normalise(got_clauses[cid].text)
        sims.append(SequenceMatcher(None, want, got).ratio())
        if want == got:
            exact += 1
        else:
            mismatched.append(cid)
        # Cells must match exactly (only typographic quotes are unified): collapsing whitespace
        # here once hid PDF cells that still contained their line wraps.
        want_tables = [tuple(tuple(_cell(c) for c in row) for row in t)
                       for t in want_clauses[cid].tables]  # fmt: skip
        got_tables = [tuple(tuple(_cell(c) for c in row) for row in t)
                      for t in got_clauses[cid].tables]  # fmt: skip
        tables_matched += sum(1 for t in want_tables if t in got_tables)

    page_problems, spanning = [], []
    if parsed.format == "pdf":
        for c in parsed.clauses:
            if c.page_start is None or c.page_end is None:
                page_problems.append(f"{c.clause_id}: no page")
            elif not (1 <= c.page_start <= c.page_end <= (parsed.pages or 0)):
                page_problems.append(f"{c.clause_id}: pages {c.page_start}-{c.page_end}")
            elif c.page_end > c.page_start:
                spanning.append(c.clause_id)

    return DocScore(
        doc_id=entry.doc_id, version=entry.version, format=parsed.format,
        metadata_ok=not errors, metadata_errors=errors,
        sections_expected=len(want_sections), sections_found=len(got_sections),
        sections_matched=len(want_sections & got_sections),
        clauses_expected=len(want_clauses), clauses_found=len(got_clauses),
        clauses_matched=len(matched), text_exact=exact,
        text_similarity=sum(sims) / len(sims) if sims else 0.0,
        tables_expected=tables_expected, tables_matched=tables_matched,
        page_problems=page_problems, spanning=spanning, mismatched_text=mismatched,
        warnings=list(parsed.warnings),
    )  # fmt: skip


def summarise(scores: list[DocScore]) -> dict[str, dict[str, float | int]]:
    """Micro-averaged figures per format."""
    out: dict[str, dict[str, float | int]] = {}
    for fmt in sorted({s.format for s in scores}):
        group = [s for s in scores if s.format == fmt]

        def ratio(num: str, den: str, group=group) -> float:
            d = sum(getattr(s, den) for s in group)
            return sum(getattr(s, num) for s in group) / d if d else 1.0

        out[fmt] = {
            "documents": len(group),
            "perfect_documents": sum(s.perfect for s in group),
            "metadata_ok": sum(s.metadata_ok for s in group),
            "section_recall": ratio("sections_matched", "sections_expected"),
            "section_precision": ratio("sections_matched", "sections_found"),
            "clause_recall": ratio("clauses_matched", "clauses_expected"),
            "clause_precision": ratio("clauses_matched", "clauses_found"),
            "clause_text_exact": ratio("text_exact", "clauses_matched"),
            "clause_text_similarity": (
                sum(s.text_similarity * s.clauses_matched for s in group)
                / max(1, sum(s.clauses_matched for s in group))
            ),
            "table_recall": ratio("tables_matched", "tables_expected"),
            "clauses_spanning_pages": sum(len(s.spanning) for s in group),
        }
    return out
