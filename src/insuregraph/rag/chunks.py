"""Structure-aware chunking with provenance (Milestone 9).

Decision (learner): **one chunk per clause**, with a context header, built from the canonical
(PDF) parse that the document graph was loaded from:

    Disability Own Occupation: Policy Wording — PW-DIS-OWN version 2 (in force from 2022-01-01)
    Section 4: When benefit starts
    4.1 Waiting period length. The waiting period is 60 days of continuous disability. …

The header carries what a bare clause lacks: which product, which version and when it applies.
Near-duplicate clauses in different products or versions ("waiting period" in five wordings)
then differ in their embeddings, not only in metadata.

- Tables are written as ``cell | cell`` rows after the prose, so their facts are retrievable.
- **Size limit:** a clause longer than ``max_chars`` is split at sentence boundaries into parts
  (each part repeats the header); tables are never split. No clause in the corpus needs it today.
- **Deterministic IDs:** ``<doc>@<version>#<clause_id>#<part>``,
  e.g. ``PW-DIS-OWN@2#PW-DIS-OWN-4.1#1``.
- ``text_sha256`` identifies the exact text that was embedded, so re-embedding is skipped when
  nothing changed.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from statistics import median

from insuregraph.corpus.validate import CatalogEntry
from insuregraph.documents.model import ParsedDocument
from insuregraph.graph.documents import CANONICAL_FORMAT, version_key

DEFAULT_MAX_CHARS = 2000  # ≈ 500 tokens; every clause today is far below this


@dataclass(frozen=True)
class Chunk:
    key: str
    text: str
    text_sha256: str
    doc_id: str
    version: int
    doc_type: str
    clause_key: str  # the Clause node it comes from (FROM_CLAUSE)
    clause_id: str
    section: int
    page_start: int | None
    page_end: int | None
    part: int
    parts: int

    @property
    def chars(self) -> int:
        return len(self.text)

    @property
    def words(self) -> int:
        return len(self.text.split())


def _in_force(e: CatalogEntry) -> str:
    if e.effective_to is None:
        return f"in force from {e.effective_from.isoformat()}"
    return f"in force {e.effective_from.isoformat()} to {e.effective_to.isoformat()}"


def _split_sentences(text: str, limit: int) -> list[str]:
    """Greedy split at sentence ends so each part is at most ``limit`` characters."""
    sentences = re.split(r"(?<=[.!?])\s+", text)
    parts, current = [], ""
    for s in sentences:
        candidate = f"{current} {s}".strip()
        if current and len(candidate) > limit:
            parts.append(current)
            current = s
        else:
            current = candidate
    return [*parts, current] if current else parts


def build_chunks(
    entries: list[CatalogEntry],
    parses: dict[tuple[str, int], dict[str, ParsedDocument]],
    max_chars: int = DEFAULT_MAX_CHARS,
) -> list[Chunk]:
    chunks: list[Chunk] = []
    for e in sorted(entries, key=lambda e: (e.doc_id, e.version)):
        doc = parses[(e.doc_id, e.version)][CANONICAL_FORMAT]
        vkey = version_key(e.doc_id, e.version)
        sections = dict(doc.sections)
        for c in doc.clauses:
            header = (
                f"{doc.title} — {e.doc_id} version {e.version} ({_in_force(e)})\n"
                f"Section {c.section}: {sections.get(c.section, '')}"
            )
            tables = "\n".join(" | ".join(row) for t in c.tables for row in t)
            budget = max(200, max_chars - len(header) - 1)
            prose_parts = _split_sentences(c.text, budget) if len(c.text) > budget else [c.text]
            bodies = prose_parts + ([tables] if tables else [])
            if (
                len(bodies) > 1
                and len(prose_parts) == 1
                and len(c.text) + len(tables) + 1 <= budget
            ):
                bodies = [f"{c.text}\n{tables}"]  # short clause + its table stay one chunk
            for i, body in enumerate(bodies, start=1):
                text = f"{header}\n{body}"
                chunks.append(Chunk(
                    key=f"{vkey}#{c.clause_id}#{i}", text=text,
                    text_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
                    doc_id=e.doc_id, version=e.version, doc_type=e.doc_type,
                    clause_key=f"{vkey}#{c.clause_id}", clause_id=c.clause_id,
                    section=c.section, page_start=c.page_start, page_end=c.page_end,
                    part=i, parts=len(bodies),
                ))  # fmt: skip
    return chunks


def chunk_statistics(chunks: list[Chunk]) -> dict[str, object]:
    chars = sorted(c.chars for c in chunks)
    words = sorted(c.words for c in chunks)
    by_type: dict[str, int] = {}
    for c in chunks:
        by_type[c.doc_type] = by_type.get(c.doc_type, 0) + 1
    return {
        "chunks": len(chunks),
        "clauses": len({c.clause_key for c in chunks}),
        "split_clauses": len({c.clause_key for c in chunks if c.parts > 1}),
        "chars": {"min": chars[0], "median": median(chars), "max": chars[-1]} if chars else {},
        "words": {"min": words[0], "median": median(words), "max": words[-1]} if words else {},
        "by_doc_type": dict(sorted(by_type.items())),
        "with_table_rows": sum(1 for c in chunks if " | " in c.text),
        "spanning_pages": sum(1 for c in chunks if (c.page_end or 0) > (c.page_start or 0)),
    }
