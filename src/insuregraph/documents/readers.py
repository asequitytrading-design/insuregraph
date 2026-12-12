"""Format readers: PDF (pdfplumber) and DOCX/HTML (pandoc) → one ``Block`` stream (M8a).

DOCX and HTML are read with pandoc's readers into its JSON AST: headings, bold leads and tables
arrive as structure. PDF has no structure, only positioned glyphs, so the PDF reader rebuilds
it from typography, which is the realistic hard case:

- **font size**: title (largest, page 1) > section heading > body text (the most common size);
- **bold font** at the start of a paragraph: the clause lead ("4.1 Waiting period length.");
- **vertical gaps**: paragraph breaks;
- **ruled tables** via ``page.find_tables()``. Words inside a table's box are excluded from the
  prose, and the table is placed in reading order at its top edge. A table continued on the
  next page with a repeated header row is merged into one table.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

from insuregraph.corpus.source import _blocks_text, _inlines, _table_rows
from insuregraph.documents.model import Block, ParsedDocument, segment

FORMATS = ("pdf", "docx", "html")


class ParseError(RuntimeError):
    """A file could not be read."""


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_file(path: Path) -> ParsedDocument:
    fmt = path.suffix.lstrip(".").lower()
    if fmt not in FORMATS:
        raise ParseError(f"Unsupported format {path.suffix!r}")
    doc = ParsedDocument(path=path.as_posix(), format=fmt, sha256=sha256(path))
    blocks = _pdf_blocks(path, doc) if fmt == "pdf" else _pandoc_blocks(path, fmt)
    return segment(blocks, doc)


# ---- DOCX / HTML via pandoc --------------------------------------------------------------------


def _para_block(content: list[dict[str, Any]]) -> Block:
    text = _inlines(content)
    if content and content[0]["t"] == "Strong":
        return Block("para", text=text, lead=_inlines(content[0]["c"]))
    if content and len(content) == 1 and content[0]["t"] == "Emph":
        return Block("control", text=text)
    return Block("para", text=text)


def _pandoc_blocks(path: Path, fmt: str) -> list[Block]:
    exe = shutil.which("pandoc")
    if exe is None:
        raise ParseError("pandoc not found on PATH")
    proc = subprocess.run([exe, "-f", fmt, "-t", "json", str(path)], capture_output=True,
                          text=True, check=False)  # fmt: skip
    if proc.returncode != 0:
        raise ParseError(f"pandoc could not read {path}: {proc.stderr.strip()}")
    ast = json.loads(proc.stdout)
    blocks: list[Block] = []
    title = ast["meta"].get("title")
    if title is not None and fmt == "docx":
        blocks.append(Block("title", text=_inlines(title["c"])))

    def walk(items: list[dict[str, Any]]) -> None:
        for b in items:
            t, c = b["t"], b.get("c")
            if t == "Div":
                if c[0][0] == "title-block-header":  # HTML title block: a Header inside a Div
                    heads = [x for x in c[1] if x["t"] == "Header"]
                    text = " ".join(_inlines(h["c"][2]) for h in heads) or _blocks_text(c[1])
                    blocks.append(Block("title", text=text))
                else:
                    walk(c[1])
            elif t == "Header":
                blocks.append(Block("heading", text=_inlines(c[2])))
            elif t in ("Para", "Plain"):
                blocks.append(_para_block(c))
            elif t == "Table":
                blocks.append(Block("table", rows=_table_rows(c)))

    walk(ast["blocks"])
    return blocks


# ---- PDF via pdfplumber -------------------------------------------------------------------------


def _lines(words: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Group words into text lines by their top coordinate (tolerance 2pt)."""
    lines: list[list[dict[str, Any]]] = []
    for w in sorted(words, key=lambda w: (round(w["top"]), w["x0"])):
        if lines and abs(lines[-1][0]["top"] - w["top"]) <= 2:
            lines[-1].append(w)
        else:
            lines.append([w])
    return [sorted(line, key=lambda w: w["x0"]) for line in lines]


def _join_words(lines: list[list[dict[str, Any]]]) -> str:
    """Rebuild text from positioned words, as a reader sees it.

    - Words that touch (gap < 1pt) are one word split by a font change: "occupation" (bold)
      + "." (regular) -> "occupation.", not "occupation .".
    - A line ending in "-" continues without a space: LibreOffice wraps "self-injury" at its
      hyphen, and the hyphen is part of the word (no automatic hyphenation is used).
    """
    out = ""
    for i, line in enumerate(lines):
        for j, w in enumerate(line):
            if j == 0:
                joins_previous_line = i > 0 and out.endswith("-")
                out += w["text"] if (joins_previous_line or not out) else " " + w["text"]
            else:
                touching = w["x0"] - line[j - 1]["x1"] < 1
                out += w["text"] if touching else " " + w["text"]
    return out


def _cell_text(cell: str | None) -> str:
    """Cell text as a reader sees it: lines wrapped inside a cell are rejoined like prose."""
    lines = [line.strip() for line in (cell or "").splitlines() if line.strip()]
    out = ""
    for line in lines:
        out += line if (not out or out.endswith("-")) else " " + line
    return out


def _inside(w: dict[str, Any], box: tuple[float, float, float, float], pad: float = 1) -> bool:
    x0, top, x1, bottom = box
    return x0 - pad <= w["x0"] and w["x1"] <= x1 + pad and top - pad <= w["top"] <= bottom + pad


def _is_bold(word: dict[str, Any]) -> bool:
    return "bold" in word["fontname"].lower()


def _pdf_blocks(path: Path, doc: ParsedDocument) -> list[Block]:
    import pdfplumber

    try:
        pdf = pdfplumber.open(path)
    except Exception as exc:  # pdfminer raises several exception types for bad files
        raise ParseError(f"pdfplumber could not open {path}: {exc}") from exc
    with pdf:
        doc.pages = len(pdf.pages)
        all_words = [
            (page.page_number, w)
            for page in pdf.pages
            for w in page.extract_words(extra_attrs=["fontname", "size"])
        ]
        body = Counter(round(w["size"], 1) for _, w in all_words).most_common(1)[0][0]
        items: list[tuple[int, float, Block | list[dict[str, Any]]]] = []
        for page in pdf.pages:
            tables = page.find_tables()
            boxes = [t.bbox for t in tables]

            def in_table(w: dict[str, Any], boxes=boxes) -> bool:
                return any(_inside(w, box) for box in boxes)

            words = [w for p, w in all_words if p == page.page_number and not in_table(w)]
            for line in _lines(words):
                items.append((page.page_number, line[0]["top"], line))
            for t in tables:
                rows = tuple(tuple(_cell_text(cell) for cell in row) for row in t.extract())
                table = Block("table", rows=rows, page=page.page_number)
                items.append((page.page_number, t.bbox[1], table))
    items.sort(key=lambda it: (it[0], it[1]))
    return _merge_tables(_pdf_paragraphs(items, body))


def _pdf_paragraphs(items: list[tuple[int, float, Any]], body: float) -> list[Block]:
    """Turn positioned lines into title/control/heading/para blocks."""
    blocks: list[Block] = []
    para: list[list[dict[str, Any]]] = []
    para_page: int | None = None
    prev_bottom: float | None = None

    def flush() -> None:
        nonlocal para, para_page
        if not para:
            return
        lead_lines: list[list[dict[str, Any]]] = []
        for line in para:  # the bold lead may wrap onto a second line
            bold = []
            for w in line:
                if not _is_bold(w):
                    break
                bold.append(w)
            if bold:
                lead_lines.append(bold)
            if len(bold) < len(line):
                break
        text = _join_words(para)
        blocks.append(Block("para", text=text, lead=_join_words(lead_lines), page=para_page))
        para, para_page = [], None

    for page, _top, item in items:
        if isinstance(item, Block):  # a table
            flush()
            blocks.append(item)
            prev_bottom = None
            continue
        line = item
        size = round(line[0]["size"], 1)
        text = " ".join(w["text"] for w in line)
        if size >= body * 1.8 and page == 1:
            flush()
            blocks.append(Block("title", text=text, page=page))
        elif size >= body * 1.3:
            flush()
            blocks.append(Block("heading", text=text, page=page))
        elif "italic" in line[0]["fontname"].lower() and " · Version " in text:
            flush()
            blocks.append(Block("control", text=text, page=page))
        else:
            gap = None if prev_bottom is None else line[0]["top"] - prev_bottom
            starts_clause = _is_bold(line[0])
            if para and (starts_clause or (gap is not None and gap > body * 0.6)):
                flush()
            if not para:
                para_page = page
            para.append(line)
            prev_bottom = max(w["bottom"] for w in line)
            continue
        prev_bottom = None
    flush()
    return blocks


def _merge_tables(blocks: list[Block]) -> list[Block]:
    """Join a table continued on the next page; drop its repeated header row."""
    out: list[Block] = []
    for b in blocks:
        prev = out[-1] if out else None
        continued = (
            b.kind == "table" and prev is not None and prev.kind == "table"
            and b.page is not None and prev.page is not None
            and b.page == (prev.page_end or prev.page) + 1
        )  # fmt: skip
        if continued:
            assert prev is not None
            rows = b.rows[1:] if b.rows and prev.rows and b.rows[0] == prev.rows[0] else b.rows
            out[-1] = Block("table", rows=prev.rows + rows, page=prev.page, page_end=b.page)
        else:
            out.append(b)
    return out
