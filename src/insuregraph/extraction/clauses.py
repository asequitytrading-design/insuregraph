"""The extractors' input: every clause with its structure (Milestone 11).

An extractor sees what a reader of the document sees: the document type, the products the
document covers (catalog metadata, not gold), the section title, the clause title and the body.
It never sees the gold annotations.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from insuregraph.corpus.source import read_source
from insuregraph.extraction.model import clause_key


@dataclass(frozen=True)
class ClauseRecord:
    key: str  # "<doc_id>@<version>#<clause_id>"
    doc_type: str
    products: tuple[str, ...]  # every product the document covers
    section_title: str
    title: str
    body: str  # the clause text without its "4.1 Title." lead


def _body(number: str, title: str, text: str) -> str:
    lead = f"{number} {title}."
    return text[len(lead) :].strip() if text.startswith(lead) else text


def load_clauses(corpus: Path) -> list[ClauseRecord]:
    with (corpus / "catalog.csv").open(newline="", encoding="utf-8") as fh:
        catalog = list(csv.DictReader(fh))
    records = []
    for entry in catalog:
        doc = read_source(corpus / entry["source"])
        sections = {s.number: s.title for s in doc.sections}
        products = tuple(p for p in entry["products"].split("|") if p)
        for c in doc.clauses:
            records.append(ClauseRecord(
                key=clause_key(entry["doc_id"], entry["version"], c.clause_id),
                doc_type=entry["doc_type"], products=products,
                section_title=sections.get(c.section, ""), title=c.title,
                body=_body(c.number, c.title, c.text),
            ))  # fmt: skip
    return records
