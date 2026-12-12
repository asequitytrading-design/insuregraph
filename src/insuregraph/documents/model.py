"""Normalised document model and the format-independent segmenter (Milestone 8a).

Every reader (PDF, DOCX, HTML) turns its file into the same stream of ``Block``s in reading
order. One segmenter then builds sections and clauses from that stream, so structure is
recovered the same way whatever the format, and differences between formats can only come
from the readers.

Recovered from *visible* text only (the rendered files carry no IDs, see M7c):
- the document number, version and effective dates from the control line
  ("PW-DIS-OWN · Version 2 · Effective from 1 January 2022");
- sections from headings "4 When benefit starts";
- clauses from paragraphs that start with a bold lead "4.1 Waiting period length.";
- the clause ID as ``<document number>-<clause number>`` (the same convention as the source).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime

DAY = r"\d{1,2} \w+ \d{4}"  # "1 January 2022"
CONTROL = re.compile(
    rf"^(?P<doc>[A-Z][A-Z0-9-]*) · Version (?P<version>\d+) · Effective "
    rf"(?:from (?P<open>{DAY})|(?P<start>{DAY}) to (?P<end>{DAY}))$"
)
HEADING = re.compile(r"^(\d+) (.+)$")
LEAD = re.compile(r"^(\d+)\.(\d+) (.+?)\.$")
TRANSLATE = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', " ": " "})


def normalise(text: str) -> str:
    """Whitespace and typographic quotes normalised, for comparing text across formats."""
    return re.sub(r"\s+", " ", text.translate(TRANSLATE)).strip()


@dataclass(frozen=True)
class Block:
    kind: str  # "title" | "control" | "heading" | "para" | "table"
    text: str = ""
    lead: str = ""  # bold lead of a paragraph ("4.1 Waiting period length."), if any
    rows: tuple[tuple[str, ...], ...] = ()  # for tables: header row first
    page: int | None = None  # 1-based page (PDF only)
    page_end: int | None = None  # last page, for a table continued across a page break


@dataclass
class ParsedClause:
    clause_id: str
    number: str
    title: str
    section: int
    text: str  # lead + prose, without table text
    tables: list[tuple[tuple[str, ...], ...]] = field(default_factory=list)
    page_start: int | None = None
    page_end: int | None = None

    def add_page(self, page: int | None) -> None:
        if page is None:
            return
        self.page_start = page if self.page_start is None else min(self.page_start, page)
        self.page_end = page if self.page_end is None else max(self.page_end, page)


@dataclass
class ParsedDocument:
    path: str
    format: str
    sha256: str
    title: str = ""
    doc_id: str = ""
    version: int | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    sections: list[tuple[int, str]] = field(default_factory=list)
    clauses: list[ParsedClause] = field(default_factory=list)
    pages: int | None = None
    warnings: list[str] = field(default_factory=list)

    def clause(self, clause_id: str) -> ParsedClause | None:
        return next((c for c in self.clauses if c.clause_id == clause_id), None)


def _date(text: str | None) -> date | None:
    return datetime.strptime(text, "%d %B %Y").date() if text else None


def segment(blocks: list[Block], doc: ParsedDocument) -> ParsedDocument:
    """Build sections and clauses from a block stream (shared by every format)."""
    section: int | None = None
    current: ParsedClause | None = None
    for b in blocks:
        if b.kind == "title":
            doc.title = normalise(f"{doc.title} {b.text}")
        elif b.kind == "control":
            m = CONTROL.match(normalise(b.text))
            if not m:
                doc.warnings.append(f"unrecognised control line {b.text!r}")
                continue
            doc.doc_id, doc.version = m["doc"], int(m["version"])
            doc.effective_from = _date(m["open"] or m["start"])
            doc.effective_to = _date(m["end"])
        elif b.kind == "heading":
            m = HEADING.match(normalise(b.text))
            if not m:
                doc.warnings.append(f"heading without a number {b.text!r}")
                continue
            section, current = int(m[1]), None
            doc.sections.append((section, m[2]))
        elif b.kind == "para":
            lead = LEAD.match(normalise(b.lead)) if b.lead else None
            if lead:
                if section is None or int(lead[1]) != section:
                    doc.warnings.append(f"clause {lead[1]}.{lead[2]} outside section {section}")
                number = f"{lead[1]}.{lead[2]}"
                current = ParsedClause(
                    clause_id=f"{doc.doc_id}-{number}", number=number, title=lead[3],
                    section=int(lead[1]), text=normalise(b.text),
                )  # fmt: skip
                current.add_page(b.page)
                doc.clauses.append(current)
            elif current is not None:  # continuation paragraph of the current clause
                current.text = normalise(f"{current.text} {b.text}")
                current.add_page(b.page)
            else:
                doc.warnings.append(f"text outside any clause: {normalise(b.text)[:60]!r}")
        elif b.kind == "table":
            if current is None:
                doc.warnings.append("table outside any clause")
                continue
            current.tables.append(b.rows)
            current.add_page(b.page)
            current.add_page(b.page_end)
    return doc
