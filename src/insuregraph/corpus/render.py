"""Render the corpus to HTML, DOCX and PDF — the files a parser will see (Milestone 7c).

Pipeline per document version (toolchain approved in M7: pandoc + LibreOffice):

    source .md --pandoc + strip-ground-truth.lua--> .html
               --pandoc + strip-ground-truth.lua--> .docx --LibreOffice--> .pdf

- **No ground truth in the output.** The Lua filter drops clause/section IDs and internal
  link targets and adds a visible document-control line ("PW-DIS-OWN · Version 2 · Effective
  from 1 January 2022"). Parsers must recover structure from visible text, as with real files.
- **Reproducible where the tools allow.** ``SOURCE_DATE_EPOCH`` is fixed, so pandoc's HTML and
  DOCX are byte-identical across runs. LibreOffice stamps PDFs with a creation time and ID, so
  PDF bytes differ per run; the authored source, not the PDF, is the ground truth.
- **Ruled tables.** pandoc's default DOCX table style has no borders, so the PDF tables have no
  ruling lines and line-based PDF table detection (M8) finds nothing. The renderer derives a
  reference DOCX from pandoc's own default and adds single-line borders to its ``Table`` style
  (benefit schedules in real policy documents are usually ruled). Borderless tables remain a
  possible harder test case later.
- **Isolated LibreOffice profile**, so rendering works even while the learner has LibreOffice
  open (a shared profile is locked by a running instance).
- Output goes to ``build/corpus/`` (git-ignored) with ``manifest.json``: source checksum,
  catalog dates, tool versions and every output's checksum and size.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

from insuregraph.corpus.validate import CatalogEntry

DEFAULT_OUT = Path("build/corpus")
FILTER = Path("corpus/render/strip-ground-truth.lua")
FORMATS = ("html", "docx", "pdf")
# Fixed timestamp for reproducible output: the dataset snapshot date, 2026-12-31 00:00 UTC.
SOURCE_DATE_EPOCH = int(datetime(2026, 12, 31, tzinfo=UTC).timestamp())
MANIFEST_SCHEMA = 1


class RenderError(RuntimeError):
    """A rendering tool is missing or failed; the message says which and why."""


def _tool(name: str, hint: str) -> str:
    exe = shutil.which(name)
    if exe is None:
        raise RenderError(f"{name} not found on PATH ({hint})")
    return exe


def _version(exe: str) -> str:
    out = subprocess.run([exe, "--version"], capture_output=True, text=True, check=False)
    return (out.stdout or out.stderr).splitlines()[0].strip() if out.returncode == 0 else "?"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _long_date(d: date) -> str:
    return f"{d.day} {d.strftime('%B')} {d.year}"


def effective_label(entry: CatalogEntry) -> str:
    if entry.effective_to is None:
        return f"Effective from {_long_date(entry.effective_from)}"
    return f"Effective {_long_date(entry.effective_from)} to {_long_date(entry.effective_to)}"


def pdf_page_count(path: Path) -> int:
    """Count page objects (``/Type /Page``, not ``/Pages``) in an uncompressed-dictionary PDF."""
    return len(re.findall(rb"/Type\s*/Page(?![a-zA-Z])", path.read_bytes()))


@dataclass(frozen=True)
class Rendered:
    entry: CatalogEntry
    source: Path
    outputs: dict[str, Path]


TABLE_BORDERS = (
    "<w:tblBorders>"
    + "".join(
        f'<w:{edge} w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        for edge in ("top", "left", "bottom", "right", "insideH", "insideV")
    )
    + "</w:tblBorders>"
)


def ruled_reference_docx(pandoc: str, target: Path) -> Path:
    """pandoc's default reference.docx with borders on the ``Table`` style (deterministic)."""
    default = target.with_suffix(".default.docx")
    # SOURCE_DATE_EPOCH here too: pandoc copies this file's zip parts (theme, fonts, settings)
    # into every DOCX with their timestamps, so the current time would make DOCX output flaky.
    env = {**os.environ, "SOURCE_DATE_EPOCH": str(SOURCE_DATE_EPOCH)}
    proc = subprocess.run(
        [pandoc, "-o", str(default), "--print-default-data-file", "reference.docx"],
        capture_output=True, env=env, check=False,
    )  # fmt: skip
    if proc.returncode != 0:
        raise RenderError(f"pandoc could not provide reference.docx: {proc.stderr!r}")
    with zipfile.ZipFile(default) as src, zipfile.ZipFile(target, "w") as dst:
        for info in src.infolist():
            data = src.read(info.filename)
            if info.filename == "word/styles.xml":
                xml = data.decode("utf-8")
                marker = '<w:style w:type="table" w:default="1" w:styleId="Table">'
                start = xml.find(marker)
                anchor = xml.find("<w:tblPr>", start)
                if start < 0 or anchor < 0:
                    raise RenderError("pandoc's reference.docx has no Table style to rule")
                at = anchor + len("<w:tblPr>")
                data = (xml[:at] + TABLE_BORDERS + xml[at:]).encode("utf-8")
            dst.writestr(info, data)  # same names, order and timestamps as pandoc's file
    default.unlink()
    return target


def _pandoc(pandoc: str, source: Path, target: Path, entry: CatalogEntry, lua: Path,
            reference_docx: Path | None = None) -> None:  # fmt: skip
    cmd = [
        pandoc, str(source), "--standalone", "--lua-filter", str(lua),
        "-f", "markdown-auto_identifiers",
        "-M", f"doc_number={entry.doc_id}",
        "-M", f"version_label=Version {entry.version}",
        "-M", f"effective_label={effective_label(entry)}",
        "-o", str(target),
    ]  # fmt: skip
    if reference_docx is not None and target.suffix == ".docx":
        cmd += ["--reference-doc", str(reference_docx)]
    env = {**os.environ, "SOURCE_DATE_EPOCH": str(SOURCE_DATE_EPOCH)}
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env, check=False)
    if proc.returncode != 0:
        raise RenderError(f"pandoc failed for {source}: {proc.stderr.strip()}")


def _libreoffice_to_pdf(soffice: str, docx_files: list[Path], timeout: int = 300) -> None:
    """Convert DOCX files to PDF next to them, in one LibreOffice run with a private profile."""
    by_dir: dict[Path, list[Path]] = {}
    for f in docx_files:
        by_dir.setdefault(f.parent, []).append(f)
    with tempfile.TemporaryDirectory(prefix="insuregraph-lo-") as profile:
        for out_dir, files in by_dir.items():
            cmd = [
                soffice, f"-env:UserInstallation=file://{profile}", "--headless",
                "--convert-to", "pdf", "--outdir", str(out_dir), *map(str, files),
            ]  # fmt: skip
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                                      check=False)  # fmt: skip
            except subprocess.TimeoutExpired as exc:
                raise RenderError(f"LibreOffice timed out after {timeout}s") from exc
            missing = [f for f in files if not f.with_suffix(".pdf").is_file()]
            if proc.returncode != 0 or missing:
                raise RenderError(
                    f"LibreOffice did not produce {[m.name for m in missing]}: "
                    f"{(proc.stderr or proc.stdout).strip()[:300]}"
                )


def render_corpus(
    corpus: Path,
    entries: list[CatalogEntry],
    out_dir: Path = DEFAULT_OUT,
    formats: tuple[str, ...] = FORMATS,
    lua: Path = FILTER,
) -> dict:
    unknown = set(formats) - set(FORMATS)
    if unknown:
        raise RenderError(f"Unknown formats {sorted(unknown)}; choose from {FORMATS}")
    pandoc = _tool("pandoc", "brew install pandoc")
    soffice = _tool("soffice", "install LibreOffice") if "pdf" in formats else None
    if not lua.is_file():
        raise RenderError(f"Lua filter not found at {lua}")

    out_dir.mkdir(parents=True, exist_ok=True)
    reference = ruled_reference_docx(pandoc, out_dir / "reference.docx")
    rendered: list[Rendered] = []
    docx_for_pdf: list[Path] = []
    for e in entries:
        source = corpus / e.source
        target_dir = out_dir / e.doc_id
        target_dir.mkdir(parents=True, exist_ok=True)
        outputs: dict[str, Path] = {}
        stem = target_dir / f"v{e.version}"
        if "html" in formats:
            _pandoc(pandoc, source, stem.with_suffix(".html"), e, lua)
            outputs["html"] = stem.with_suffix(".html")
        if "docx" in formats or "pdf" in formats:
            _pandoc(pandoc, source, stem.with_suffix(".docx"), e, lua, reference)
            if "docx" in formats:
                outputs["docx"] = stem.with_suffix(".docx")
            if "pdf" in formats:
                docx_for_pdf.append(stem.with_suffix(".docx"))
                outputs["pdf"] = stem.with_suffix(".pdf")
        rendered.append(Rendered(e, source, outputs))
    if soffice and docx_for_pdf:
        _libreoffice_to_pdf(soffice, docx_for_pdf)

    manifest = {
        "schema_version": MANIFEST_SCHEMA,
        "synthetic": True,
        "source_date_epoch": SOURCE_DATE_EPOCH,
        "tools": {
            "pandoc": _version(pandoc),
            **({"libreoffice": _version(soffice)} if soffice else {}),
        },
        "filter": {"path": lua.as_posix(), "sha256": _sha256(lua)},
        "reference_docx": {
            "path": reference.as_posix(),
            "sha256": _sha256(reference),
            "tables": "single-line borders added to pandoc's Table style",
        },  # fmt: skip
        "documents": [
            {
                "doc_id": r.entry.doc_id,
                "version": r.entry.version,
                "doc_type": r.entry.doc_type,
                "products": list(r.entry.products),
                "effective_from": r.entry.effective_from.isoformat(),
                "effective_to": r.entry.effective_to.isoformat() if r.entry.effective_to else None,
                "source": r.source.as_posix(),
                "source_sha256": _sha256(r.source),
                "outputs": {
                    fmt: {
                        "path": path.as_posix(),
                        "sha256": _sha256(path),
                        "bytes": path.stat().st_size,
                        **({"pages": pdf_page_count(path)} if fmt == "pdf" else {}),
                    }
                    for fmt, path in r.outputs.items()
                },
            }
            for r in rendered
        ],
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest
