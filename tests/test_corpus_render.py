"""Tests for corpus rendering (Milestone 7c). Need pandoc; the PDF test also needs LibreOffice."""

from __future__ import annotations

import json
import re
import shutil
import zipfile
from datetime import date
from pathlib import Path

import pytest

from insuregraph.cli import EXIT_DATA_INVALID, EXIT_OK, main
from insuregraph.corpus.render import (
    RenderError,
    effective_label,
    pdf_page_count,
    render_corpus,
    ruled_reference_docx,
)
from insuregraph.corpus.validate import CatalogEntry

REPO = Path(__file__).resolve().parents[1]
CORPUS = REPO / "corpus"
LUA = CORPUS / "render" / "strip-ground-truth.lua"
CLAUSE_ID = re.compile(r"\b(?:PW|DD|CG|BR)[A-Z0-9-]*-\d+\.\d+\b")

pytestmark = pytest.mark.skipif(shutil.which("pandoc") is None, reason="pandoc not installed")
needs_soffice = pytest.mark.skipif(shutil.which("soffice") is None, reason="LibreOffice missing")


def entry(doc_id: str, version: int, start: date, end: date | None, doc_type="policy_wording",
          products=("PR_DIS_OWN",)) -> CatalogEntry:  # fmt: skip
    return CatalogEntry(doc_id, version, doc_type, "t", products, start, end,
                        f"source/{doc_id}/v{version}.md")  # fmt: skip


V1 = entry("PW-DIS-OWN", 1, date(2017, 1, 1), date(2021, 12, 31))
V2 = entry("PW-DIS-OWN", 2, date(2022, 1, 1), None)


def docx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        return "".join(z.read(n).decode("utf-8") for n in z.namelist() if n.endswith(".xml"))


@pytest.fixture(scope="module")
def rendered(tmp_path_factory) -> tuple[Path, dict]:
    out = tmp_path_factory.mktemp("render")
    manifest = render_corpus(CORPUS, [V1, V2], out, ("html", "docx"), LUA)
    return out, manifest


# ---- no ground truth in the output ---------------------------------------------------------


def test_html_has_no_clause_ids_or_internal_links(rendered) -> None:
    out, _ = rendered
    html = (out / "PW-DIS-OWN" / "v2.html").read_text(encoding="utf-8")
    assert not CLAUSE_ID.search(html) and 'href="#' not in html
    assert 'id="PW-DIS-OWN' not in html and 'class="clause"' not in html
    assert "4.1 Waiting period length." in html  # visible numbering stays
    assert "as in DD clause 2.1" in html  # cross-reference kept as plain text
    assert html.count("<table") == 1


def test_docx_has_no_ground_truth_but_keeps_tables(rendered) -> None:
    out, _ = rendered
    xml = docx_text(out / "PW-DIS-OWN" / "v2.docx")
    assert not CLAUSE_ID.search(xml)
    assert "doc_type" not in xml and "policy_wording" not in xml  # front matter not leaked
    assert xml.count("<w:tbl>") == 1 and "INR 2,50,000" in xml
    assert "2026-12-31T00:00:00Z" in xml  # fixed SOURCE_DATE_EPOCH, not the current time


def test_document_control_line_is_visible(rendered) -> None:
    out, _ = rendered
    assert "PW-DIS-OWN · Version 2 · Effective from 1 January 2022" in (
        out / "PW-DIS-OWN" / "v2.html"
    ).read_text(encoding="utf-8")
    assert "Effective 1 January 2017 to 31 December 2021" in docx_text(
        out / "PW-DIS-OWN" / "v1.docx"
    )


def test_effective_labels() -> None:
    assert effective_label(V2) == "Effective from 1 January 2022"
    assert effective_label(V1) == "Effective 1 January 2017 to 31 December 2021"


# ---- reproducibility and manifest ------------------------------------------------------------


def test_html_and_docx_are_byte_reproducible(rendered, tmp_path: Path) -> None:
    _, first = rendered
    second = render_corpus(CORPUS, [V1, V2], tmp_path, ("html", "docx"), LUA)
    sha = lambda m: {(d["doc_id"], d["version"], f): o["sha256"]  # noqa: E731
                     for d in m["documents"] for f, o in d["outputs"].items()}  # fmt: skip
    assert sha(first) == sha(second)


def test_reference_docx_parts_carry_the_fixed_date_not_the_current_time(tmp_path: Path) -> None:
    """Regression: pandoc copies these zip parts into every DOCX. With the current time in them,
    two renders that straddle a 2-second zip-timestamp boundary differed (a flaky
    byte-reproducibility test, found in M12a)."""
    ref = ruled_reference_docx(shutil.which("pandoc"), tmp_path / "reference.docx")
    with zipfile.ZipFile(ref) as z:
        assert {i.date_time for i in z.infolist()} == {(2026, 12, 31, 0, 0, 0)}


def test_manifest_records_provenance(rendered) -> None:
    out, manifest = rendered
    on_disk = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert on_disk == manifest and manifest["synthetic"] is True
    doc = manifest["documents"][1]
    assert (doc["doc_id"], doc["version"], doc["effective_from"], doc["effective_to"]) == (
        "PW-DIS-OWN", 2, "2022-01-01", None,
    )  # fmt: skip
    assert set(doc["outputs"]) == {"html", "docx"} and len(doc["source_sha256"]) == 64
    assert manifest["tools"]["pandoc"].startswith("pandoc ")


def test_unknown_format_is_refused(tmp_path: Path) -> None:
    with pytest.raises(RenderError, match="Unknown formats"):
        render_corpus(CORPUS, [V1], tmp_path, ("rtf",), LUA)


# ---- PDF --------------------------------------------------------------------------------------


@needs_soffice
def test_pdf_is_produced_with_pages(tmp_path: Path) -> None:
    manifest = render_corpus(CORPUS, [V2], tmp_path, ("pdf",), LUA)
    pdf = tmp_path / "PW-DIS-OWN" / "v2.pdf"
    assert pdf.read_bytes().startswith(b"%PDF")
    assert pdf_page_count(pdf) == manifest["documents"][0]["outputs"]["pdf"]["pages"] >= 1
    assert set(manifest["documents"][0]["outputs"]) == {"pdf"}  # docx is an intermediate only


# ---- CLI --------------------------------------------------------------------------------------


def _cli(tmp_path: Path, corpus: Path, out: Path) -> int:
    return main(["--env-file", str(tmp_path / "none.env"), "--log-level", "WARNING", "corpus",
                 "render", "--corpus", str(corpus), "--data-dir", str(REPO / "data"),
                 "--ontology", str(REPO / "ontology" / "insuregraph.owl"),
                 "--out", str(out), "--formats", "html"])  # fmt: skip


def test_cli_renders_valid_corpus(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.chdir(REPO)  # the Lua filter path is relative to the repository
    assert _cli(tmp_path, CORPUS, tmp_path / "out") == EXIT_OK
    assert len(list((tmp_path / "out").glob("*/*.html"))) == 12
    assert "Rendered 12 document version(s)" in capsys.readouterr().out


def test_cli_refuses_an_invalid_corpus(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(REPO)
    broken = tmp_path / "corpus"
    shutil.copytree(CORPUS, broken)
    src = broken / "source" / "DD" / "v1.md"
    src.write_text(src.read_text(encoding="utf-8").replace("synthetic: true", "synthetic: false"),
                   encoding="utf-8")  # fmt: skip
    assert _cli(tmp_path, broken, tmp_path / "out") == EXIT_DATA_INVALID
    assert not (tmp_path / "out").exists()
