"""Read an authored corpus document (pandoc Markdown) into a typed structure.

The source is parsed by pandoc itself (``pandoc -t json``), the same tool that renders it in
M7c, so the validator and the renderer can never disagree about the structure. The JSON AST
gives the front matter, level-1 headers (sections) and fenced divs (clauses). This module
turns them into ``SourceDocument`` → ``Section`` → ``Clause`` with plain text, tables and
cross-reference targets. Malformed structure is *recorded* here and reported by the validator.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

CLAUSE_TITLE = re.compile(r"^(\d+)\.(\d+) (.+?)\.$")


class PandocError(RuntimeError):
    """pandoc is missing or could not read a source file."""


@dataclass(frozen=True)
class Clause:
    clause_id: str
    section: int
    number: str  # "4.1" as written in the text
    title: str
    text: str  # plain text including the "4.1 Title." lead
    links: tuple[str, ...]  # "#target" cross-references, without '#'
    tables: tuple[tuple[tuple[str, ...], ...], ...]  # rows of cells, header row first


@dataclass(frozen=True)
class Section:
    section_id: str
    number: int
    title: str


@dataclass
class SourceDocument:
    path: Path
    meta: dict[str, Any]
    sections: list[Section] = field(default_factory=list)
    clauses: list[Clause] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)  # structural problems found while reading

    def clause(self, clause_id: str) -> Clause | None:
        return next((c for c in self.clauses if c.clause_id == clause_id), None)


def pandoc_json(path: Path) -> dict[str, Any]:
    exe = shutil.which("pandoc")
    if exe is None:
        raise PandocError("pandoc not found on PATH (brew install pandoc); it reads the sources")
    proc = subprocess.run(
        [exe, "-f", "markdown", "-t", "json", str(path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise PandocError(f"pandoc could not read {path}: {proc.stderr.strip()}")
    return json.loads(proc.stdout)


# ---- AST helpers -----------------------------------------------------------------------------


def _meta(value: dict[str, Any]) -> Any:
    kind, content = value["t"], value.get("c")
    if kind == "MetaBool":
        return content
    if kind in ("MetaInlines", "MetaBlocks"):
        return _inlines(content) if kind == "MetaInlines" else _blocks_text(content)
    if kind == "MetaString":
        return content
    if kind == "MetaList":
        return [_meta(v) for v in content]
    if kind == "MetaMap":
        return {k: _meta(v) for k, v in content.items()}
    return content


def _inlines(items: list[dict[str, Any]]) -> str:
    out = []
    for it in items:
        t, c = it["t"], it.get("c")
        if t == "Str":
            out.append(c)
        elif t in ("Space", "SoftBreak", "LineBreak"):
            out.append(" ")
        elif t in ("Strong", "Emph", "Underline", "SmallCaps", "Strikeout", "Superscript",
                   "Subscript"):  # fmt: skip
            out.append(_inlines(c))
        elif t in ("Link", "Span"):
            out.append(_inlines(c[1]))
        elif t == "Quoted":
            out.append('"' + _inlines(c[1]) + '"')
        elif t == "Code":
            out.append(c[1])
    return "".join(out)


def _links(node: Any) -> list[str]:
    """All internal link targets ('#id') anywhere under ``node``."""
    found: list[str] = []
    if isinstance(node, dict):
        if node.get("t") == "Link":
            target = node["c"][2][0]
            if target.startswith("#"):
                found.append(target[1:])
        for v in node.values():
            found += _links(v)
    elif isinstance(node, list):
        for v in node:
            found += _links(v)
    return found


def _cell_text(cell: list[Any]) -> str:
    # pandoc 3 cell: [attr, alignment, rowspan, colspan, blocks]
    return _blocks_text(cell[4]).strip()


def _table_rows(table: list[Any]) -> tuple[tuple[str, ...], ...]:
    # Table: [attr, caption, colspecs, head, bodies, foot]; head/foot: [attr, rows];
    # body: [attr, row_head_columns, head_rows, rows]; row: [attr, cells]
    _, _, _, head, bodies, _ = table
    rows = list(head[1])
    for body in bodies:
        rows += body[2] + body[3]
    return tuple(tuple(_cell_text(cell) for cell in row[1]) for row in rows)


def _blocks_text(blocks: list[dict[str, Any]]) -> str:
    parts = []
    for b in blocks:
        t, c = b["t"], b.get("c")
        if t in ("Para", "Plain"):
            parts.append(_inlines(c))
        elif t == "Table":
            parts.append("\n".join(" | ".join(r) for r in _table_rows(c)))
        elif t in ("BulletList", "OrderedList"):
            items = c if t == "BulletList" else c[1]
            parts += ["- " + _blocks_text(i) for i in items]
        elif t == "Div":
            parts.append(_blocks_text(c[1]))
    return "\n".join(p for p in parts if p)


# ---- document ------------------------------------------------------------------------------


def read_source(path: Path) -> SourceDocument:
    ast = pandoc_json(path)
    doc = SourceDocument(path=path, meta={k: _meta(v) for k, v in ast["meta"].items()})
    doc_id = str(doc.meta.get("doc_id", ""))
    current: Section | None = None
    for block in ast["blocks"]:
        t, c = block["t"], block.get("c")
        if t == "Header":
            level, (hid, _classes, _attrs), inlines = c
            title = _inlines(inlines)
            m = re.match(r"^(\d+) (.+)$", title)
            if level != 1 or not m:
                doc.problems.append(f"heading {title!r}: expected level-1 '# <n> <title>'")
                continue
            current = Section(hid, int(m.group(1)), m.group(2))
            doc.sections.append(current)
            if hid != f"{doc_id}-s{current.number}":
                doc.problems.append(
                    f"section {current.number}: id {hid!r} != {doc_id}-s{current.number}"
                )
        elif t == "Div" and "clause" in c[0][1]:
            cid, blocks = c[0][0], c[1]
            text = _blocks_text(blocks)
            lead = _inlines(blocks[0]["c"][0]["c"]) if blocks and blocks[0]["t"] == "Para" and \
                blocks[0]["c"] and blocks[0]["c"][0]["t"] == "Strong" else ""  # fmt: skip
            m = CLAUSE_TITLE.match(lead)
            if current is None:
                doc.problems.append(f"clause {cid!r} appears before any section")
                continue
            if not m:
                doc.problems.append(f"clause {cid!r}: text must start with **<n>.<m> <Title>.**")
                continue
            tables = tuple(_table_rows(b["c"]) for b in blocks if b["t"] == "Table")
            doc.clauses.append(
                Clause(
                    cid,
                    current.number,
                    f"{m.group(1)}.{m.group(2)}",
                    m.group(3),
                    text,
                    tuple(_links(blocks)),
                    tables,
                )  # fmt: skip
            )
        else:
            doc.problems.append(f"{t} block outside any clause (all content must be in a clause)")
    return doc
