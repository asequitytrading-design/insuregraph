"""Tests for document parsing and scoring (Milestone 8a).

Renders three representative documents into a temp dir (all formats), parses them back and
scores against the authored source. Unit tests cover the tricky PDF rules and the segmenter.
"""

from __future__ import annotations

import re
import shutil
import zipfile
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from insuregraph.cli import EXIT_OK, main
from insuregraph.corpus.render import render_corpus
from insuregraph.corpus.source import read_source
from insuregraph.corpus.validate import read_catalog
from insuregraph.documents.model import Block, ParsedDocument, segment
from insuregraph.documents.pipeline import StaleRenderError, parse_corpus
from insuregraph.documents.readers import _join_words, _merge_tables, parse_file
from insuregraph.documents.score import score_document

REPO = Path(__file__).resolve().parents[1]
CORPUS = REPO / "corpus"
PRODUCTS = {"PR_TERM20", "PR_TERM30", "PR_WHOLE", "PR_CI_PLUS", "PR_DIS_OWN", "PR_DIS_ANY"}
SAMPLE = {("PW-DIS-OWN", 1), ("PW-CI-PLUS", 2), ("CG", 1)}
HAS_SOFFICE = shutil.which("soffice") is not None
FORMATS = ("html", "docx", "pdf") if HAS_SOFFICE else ("html", "docx")

pytestmark = pytest.mark.skipif(shutil.which("pandoc") is None, reason="pandoc not installed")


@pytest.fixture(scope="module")
def entries():
    return [e for e in read_catalog(CORPUS, PRODUCTS, []) if (e.doc_id, e.version) in SAMPLE]


@pytest.fixture(scope="module")
def rendered(tmp_path_factory, entries) -> Path:
    out = tmp_path_factory.mktemp("rendered")
    render_corpus(CORPUS, entries, out, FORMATS, CORPUS / "render" / "strip-ground-truth.lua")
    return out


def _score(rendered: Path, entry, fmt: str):
    parsed = parse_file(rendered / entry.doc_id / f"v{entry.version}.{fmt}")
    return parsed, score_document(parsed, read_source(CORPUS / entry.source), entry)


# ---- every sample file reproduces its source ---------------------------------------------------


@pytest.mark.parametrize("fmt", FORMATS)
def test_sample_documents_parse_perfectly(rendered: Path, entries, fmt: str) -> None:
    for e in entries:
        parsed, score = _score(rendered, e, fmt)
        assert score.perfect, (e.doc_id, e.version, fmt, score)
        assert parsed.warnings == []


def test_metadata_comes_from_the_visible_control_line(rendered: Path, entries) -> None:
    v1 = next(e for e in entries if e.doc_id == "PW-DIS-OWN")
    parsed = parse_file(rendered / "PW-DIS-OWN" / "v1.docx")
    assert (parsed.doc_id, parsed.version) == ("PW-DIS-OWN", 1)
    assert (parsed.effective_from, parsed.effective_to) == (v1.effective_from, v1.effective_to)


@pytest.mark.skipif(not HAS_SOFFICE, reason="LibreOffice missing")
def test_pdf_split_table_is_merged_with_page_range(rendered: Path) -> None:
    parsed = parse_file(rendered / "PW-CI-PLUS" / "v2.pdf")
    clause = parsed.clause("PW-CI-PLUS-3.2")
    table = clause.tables[0]
    assert len(clause.tables) == 1 and len(table) == 11  # header + 10 conditions, header once
    assert table[0] == ("Condition", "Severity required") and table.count(table[0]) == 1
    assert (clause.page_start, clause.page_end) == (1, 2)


def test_reference_docx_rules_the_tables(rendered: Path) -> None:
    """pandoc rewrites styles.xml (attribute order changes), so check structure, not text."""
    with zipfile.ZipFile(rendered / "PW-CI-PLUS" / "v2.docx") as z:
        styles = z.read("word/styles.xml").decode("utf-8")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        assert re.search(rf'<w:{edge}\b[^>]*w:val="single"', styles), edge


# ---- PDF text reconstruction -----------------------------------------------------------------


def w(text: str, x0: float, x1: float) -> dict:
    return {"text": text, "x0": x0, "x1": x1}


def test_touching_words_are_joined() -> None:
    """A font change splits "occupation." into bold "occupation" and regular "."."""
    line = [w("any", 0, 20), w("occupation", 23, 80), w(".", 80.2, 83)]
    assert _join_words([line]) == "any occupation."


def test_line_ending_in_hyphen_continues_the_word() -> None:
    assert _join_words([[w("intentional", 0, 50), w("self-", 53, 75)],
                        [w("injury.", 0, 30)]]) == "intentional self-injury."  # fmt: skip
    assert _join_words([[w("end", 0, 20)], [w("next", 0, 20)]]) == "end next"


def test_continued_table_merges_only_on_the_next_page() -> None:
    a = Block("table", rows=(("H", "V"), ("a", "1")), page=1)
    b = Block("table", rows=(("H", "V"), ("b", "2")), page=2)
    merged = _merge_tables([a, b])
    assert len(merged) == 1 and merged[0].rows == (("H", "V"), ("a", "1"), ("b", "2"))
    assert (merged[0].page, merged[0].page_end) == (1, 2)
    far = Block("table", rows=b.rows, page=3)
    assert len(_merge_tables([a, far])) == 2


# ---- segmenter ---------------------------------------------------------------------------------


def _segment(blocks: list[Block]) -> ParsedDocument:
    return segment(blocks, ParsedDocument(path="x", format="html", sha256=""))


def test_segmenter_builds_sections_and_clauses() -> None:
    doc = _segment([
        Block("control", text="PW-X · Version 1 · Effective 1 January 2017 to 31 December 2021"),
        Block("heading", text="2 Definitions"),
        Block("para", text="2.1 Term. Meaning.", lead="2.1 Term."),
        Block("para", text="More text."),
        Block("table", rows=(("a", "b"),)),
    ])  # fmt: skip
    assert (doc.doc_id, doc.version) == ("PW-X", 1)
    assert (doc.effective_from, doc.effective_to) == (date(2017, 1, 1), date(2021, 12, 31))
    assert doc.sections == [(2, "Definitions")]
    clause = doc.clause("PW-X-2.1")
    assert clause.text == "2.1 Term. Meaning. More text." and clause.tables == [(("a", "b"),)]


def test_segmenter_reports_stray_content() -> None:
    doc = _segment([Block("para", text="orphan"), Block("table", rows=(("a",),)),
                    Block("control", text="not a control line")])  # fmt: skip
    assert any("text outside any clause" in m for m in doc.warnings)
    assert any("table outside any clause" in m for m in doc.warnings)
    assert any("unrecognised control line" in m for m in doc.warnings)


# ---- scoring detects problems ----------------------------------------------------------------


def test_score_detects_missing_clause_and_changed_text(rendered: Path, entries) -> None:
    entry = next(e for e in entries if e.doc_id == "CG")
    parsed = parse_file(rendered / "CG" / "v1.html")
    parsed.clauses = parsed.clauses[1:]
    parsed.clauses[0] = replace(parsed.clauses[0], text=parsed.clauses[0].text + " extra")
    parsed.version = 9
    score = score_document(parsed, read_source(CORPUS / entry.source), entry)
    assert not score.perfect and not score.metadata_ok
    assert score.clauses_matched == score.clauses_expected - 1
    assert score.mismatched_text == [parsed.clauses[0].clause_id]


# ---- pipeline and CLI --------------------------------------------------------------------------


class _Report:
    def __init__(self, entries) -> None:
        self.entries = entries
        self.documents = {(e.doc_id, e.version): read_source(CORPUS / e.source) for e in entries}


def test_stale_render_is_refused(rendered: Path, entries, tmp_path: Path) -> None:
    corpus = tmp_path / "corpus"
    shutil.copytree(CORPUS, corpus)
    src = corpus / "source" / "CG" / "v1.md"
    src.write_text(src.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(StaleRenderError, match="changed: \\['CG v1'\\]"):
        parse_corpus(corpus, _Report(entries), rendered, ("html",))


def test_pipeline_writes_normalised_json(rendered: Path, entries) -> None:
    parsed, scores, _ = parse_corpus(CORPUS, _Report(entries), rendered, ("html",))
    assert len(parsed) == 3 and all(s.perfect for s in scores)
    assert (rendered / "parsed" / "CG" / "v1.html.json").is_file()


def test_cli_parse_requires_a_render(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.chdir(REPO)
    code = main(["--env-file", str(tmp_path / "none.env"), "--log-level", "ERROR", "corpus",
                 "parse", "--rendered", str(tmp_path / "nothing")])  # fmt: skip
    assert code == 2


def test_cli_parse_full_corpus_html(tmp_path: Path, monkeypatch, capsys) -> None:
    """End to end on every document (HTML only, to keep the test fast)."""
    monkeypatch.chdir(REPO)
    out = tmp_path / "rendered"
    env = ["--env-file", str(tmp_path / "none.env"), "--log-level", "WARNING"]
    assert main([*env, "corpus", "render", "--out", str(out), "--formats", "html"]) == EXIT_OK
    report = tmp_path / "parsing.md"
    assert main([*env, "corpus", "parse", "--rendered", str(out), "--formats", "html",
                 "--report", str(report)]) == EXIT_OK  # fmt: skip
    assert "| Documents (perfect / total) | 12 / 12 |" in report.read_text(encoding="utf-8")


def test_scorer_does_not_forgive_wrapped_table_cells(rendered: Path, entries) -> None:
    """A lenient (whitespace-collapsing) cell comparison once hid PDF cells with line wraps."""
    entry = next(e for e in entries if e.doc_id == "PW-CI-PLUS")
    parsed = parse_file(rendered / "PW-CI-PLUS" / "v2.html")
    clause = parsed.clause("PW-CI-PLUS-3.2")
    rows = list(clause.tables[0])
    rows[-1] = (rows[-1][0], rows[-1][1].replace(" of the body", " of the\nbody"))
    clause.tables[0] = tuple(rows)
    score = score_document(parsed, read_source(CORPUS / entry.source), entry)
    assert score.tables_matched == score.tables_expected - 1 and not score.perfect
