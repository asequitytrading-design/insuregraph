"""Tests for the synthetic document corpus (Milestone 7).

Each negative test copies the real corpus to a temp dir, breaks one thing and expects one
specific problem — the same "one defect per fixture" idea as the SHACL fixtures.
"""

from __future__ import annotations

import shutil
from datetime import date
from pathlib import Path

import pytest

from insuregraph.cli import EXIT_DATA_INVALID, EXIT_OK, main
from insuregraph.corpus.source import read_source
from insuregraph.corpus.validate import validate_corpus
from insuregraph.domain.models import Policy, Product
from insuregraph.ingestion.readers import read_records
from insuregraph.ontology.inventory import build_inventory, load_ontology

REPO = Path(__file__).resolve().parents[1]
CORPUS = REPO / "corpus"

pytestmark = pytest.mark.skipif(shutil.which("pandoc") is None, reason="pandoc not installed")


@pytest.fixture(scope="module")
def context():
    raw = REPO / "data" / "raw"
    policies = read_records(raw / "policies.csv", Policy)
    return (
        {p.product_id for p in read_records(raw / "products.csv", Product)},
        [(p.product_id, p.issue_date) for p in policies],
        build_inventory(load_ontology(REPO / "ontology" / "insuregraph.owl")).term_kinds(),
    )


def run(corpus: Path, context):
    return validate_corpus(corpus, *context)


@pytest.fixture
def copy(tmp_path: Path) -> Path:
    dst = tmp_path / "corpus"
    shutil.copytree(CORPUS, dst)
    return dst


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1, old
    path.write_text(text.replace(old, new), encoding="utf-8")


# ---- the real corpus ---------------------------------------------------------------------------


def test_corpus_is_consistent(context) -> None:
    report = run(CORPUS, context)
    assert report.problems == []
    assert {(e.doc_id, e.version) for e in report.entries} == {
        ("DD", 1), ("PW-DIS-OWN", 1), ("PW-DIS-OWN", 2), ("PW-DIS-ANY", 1), ("PW-CI-PLUS", 1),
        ("PW-CI-PLUS", 2), ("PW-TERM20", 1), ("PW-TERM30", 1), ("PW-WHOLE", 1), ("CG", 1),
        ("BR-DIS-OWN", 1), ("BR-CI-PLUS", 1),
    }  # fmt: skip
    assert sum(len(d.clauses) for d in report.documents.values()) == 139


def test_version_aware_coverage(context) -> None:
    """ADR-0002: every PR_DIS_OWN policy maps to exactly one wording version."""
    report = run(CORPUS, context)
    assert report.coverage["PR_DIS_OWN"] == {"PW-DIS-OWN v1": 29, "PW-DIS-OWN v2": 37}
    assert report.coverage["PR_CI_PLUS"] == {"PW-CI-PLUS v1": 36, "PW-CI-PLUS v2": 31}
    assert sum(sum(c.values()) for c in report.coverage.values()) == 430  # every policy
    v1 = next(e for e in report.entries if (e.doc_id, e.version) == ("PW-DIS-OWN", 1))
    assert v1.in_force(date(2021, 12, 31)) and not v1.in_force(date(2022, 1, 1))


def test_source_structure_is_parsed() -> None:
    doc = read_source(CORPUS / "source" / "PW-DIS-OWN" / "v2.md")
    assert doc.meta["synthetic"] is True and doc.problems == []
    schedule = doc.clause("PW-DIS-OWN-3.2")
    assert schedule.tables[0][0] == ("Item", "Amount")
    assert ("Maximum monthly benefit", "INR 2,50,000") in schedule.tables[0]
    assert doc.clause("PW-DIS-OWN-2.1").links == ("DD-2.1",)
    assert doc.clause("PW-DIS-OWN-4.1").text.startswith("4.1 Waiting period length.")


def test_versions_differ_where_intended() -> None:
    """Similar-but-different clauses: same ID, deliberately changed text (GQ-016, GQ-017)."""
    v1 = read_source(CORPUS / "source" / "PW-DIS-OWN" / "v1.md")
    v2 = read_source(CORPUS / "source" / "PW-DIS-OWN" / "v2.md")
    assert "not working in any occupation" in v1.clause("PW-DIS-OWN-2.1").text
    assert "even if they are working in another occupation" in v2.clause("PW-DIS-OWN-2.1").text
    assert "90 days" in v1.clause("PW-DIS-OWN-4.1").text
    assert "60 days" in v2.clause("PW-DIS-OWN-4.1").text
    changed = {
        c.clause_id for c in v2.clauses
        if v1.clause(c.clause_id) is None or v1.clause(c.clause_id).text != c.text
    }  # fmt: skip
    assert changed == {
        "PW-DIS-OWN-1.1", "PW-DIS-OWN-2.1", "PW-DIS-OWN-3.2", "PW-DIS-OWN-3.4",
        "PW-DIS-OWN-4.1", "PW-DIS-OWN-4.2",
    }  # fmt: skip


def _diff(doc_id: str) -> tuple[set[str], set[str]]:
    v1 = read_source(CORPUS / "source" / doc_id / "v1.md")
    v2 = read_source(CORPUS / "source" / doc_id / "v2.md")
    added = {c.clause_id for c in v2.clauses if v1.clause(c.clause_id) is None}
    changed = {
        c.clause_id
        for c in v2.clauses
        if v1.clause(c.clause_id) is not None and v1.clause(c.clause_id).text != c.text
    }
    return changed, added  # fmt: skip


def test_ci_exclusion_changes_between_versions() -> None:
    """GQ-018 ground truth: which critical-illness exclusions changed from v1 to v2."""
    changed, added = _diff("PW-CI-PLUS")
    exclusions = {c for c in changed | added if c.startswith("PW-CI-PLUS-5.")}
    assert exclusions == {"PW-CI-PLUS-5.2", "PW-CI-PLUS-5.4", "PW-CI-PLUS-5.5"}
    assert added == {"PW-CI-PLUS-5.5"}
    assert changed == {"PW-CI-PLUS-1.1", "PW-CI-PLUS-3.2", "PW-CI-PLUS-5.2", "PW-CI-PLUS-5.4"}


def test_similar_but_different_products() -> None:
    own = read_source(CORPUS / "source" / "PW-DIS-OWN" / "v1.md")
    anyo = read_source(CORPUS / "source" / "PW-DIS-ANY" / "v1.md")
    assert "90 days" in own.clause("PW-DIS-OWN-4.1").text
    assert "180 days" in anyo.clause("PW-DIS-ANY-4.1").text
    term20 = read_source(CORPUS / "source" / "PW-TERM20" / "v1.md")
    term30 = read_source(CORPUS / "source" / "PW-TERM30" / "v1.md")
    assert "20 years" in term20.clause("PW-TERM20-2.2").text
    assert "30 years" in term30.clause("PW-TERM30-2.2").text
    assert term30.clause("PW-TERM30-2.4") is not None and term20.clause("PW-TERM20-2.4") is None


def test_brochure_paraphrases_the_current_version_only() -> None:
    """A version trap: the brochure says 60 days, true only for policies from 2022."""
    brochure = read_source(CORPUS / "source" / "BR-DIS-OWN" / "v1.md")
    assert "60-day waiting period" in brochure.clause("BR-DIS-OWN-1.2").text
    assert "policy wording" in brochure.clause("BR-DIS-OWN-2.1").text


def test_every_document_says_it_is_fictional() -> None:
    for path in (CORPUS / "source").glob("*/*.md"):
        text = path.read_text(encoding="utf-8")
        assert "synthetic: true" in text and "fictional" in text.lower(), path


# ---- one defect at a time ----------------------------------------------------------------------


def test_overlapping_versions(copy: Path, context) -> None:
    edit(
        copy / "catalog.csv",
        "PR_DIS_OWN,2022-01-01,,source/PW-DIS-OWN/v2",
        "PR_DIS_OWN,2021-06-01,,source/PW-DIS-OWN/v2",
    )
    problems = run(copy, context).problems
    assert any("v2 must start the day after v1 ends (2022-01-01)" in p for p in problems)
    assert any("covered by 2 wording versions" in p for p in problems)


def test_gap_between_versions(copy: Path, context) -> None:
    edit(
        copy / "catalog.csv",
        "PR_DIS_OWN,2022-01-01,,source/PW-DIS-OWN/v2",
        "PR_DIS_OWN,2022-02-01,,source/PW-DIS-OWN/v2",
    )
    problems = run(copy, context).problems
    assert any("covered by 0 wording versions" in p for p in problems)


def test_product_without_wording(copy: Path, context) -> None:
    line = (
        "PW-WHOLE,1,policy_wording,Whole Life: Policy Wording,PR_WHOLE,2017-01-01,,"
        "source/PW-WHOLE/v1.md\n"
    )
    edit(copy / "catalog.csv", line, "")
    (copy / "source" / "PW-WHOLE" / "v1.md").unlink()
    problems = run(copy, context).problems
    assert any("PR_WHOLE: has policies but no policy_wording" in p for p in problems)


def test_unknown_product(copy: Path, context) -> None:
    edit(
        copy / "catalog.csv",
        "PR_DIS_OWN|PR_DIS_ANY,2017-01-01,,source/DD",
        "PR_DIS_OWN|PR_NOPE,2017-01-01,,source/DD",
    )
    assert any("['PR_NOPE'] not in products.csv" in p for p in run(copy, context).problems)


def test_front_matter_must_match_catalog(copy: Path, context) -> None:
    edit(copy / "source" / "PW-DIS-OWN" / "v2.md", "version: 2", "version: 3")
    assert any("front matter version='3'" in p for p in run(copy, context).problems)


def test_synthetic_flag_required(copy: Path, context) -> None:
    edit(copy / "source" / "DD" / "v1.md", "synthetic: true", "synthetic: false")
    assert any("synthetic: true" in p for p in run(copy, context).problems)


def test_content_outside_a_clause(copy: Path, context) -> None:
    edit(copy / "source" / "DD" / "v1.md", "# 2 Occupation-based definitions {#DD-s2}\n",
         "# 2 Occupation-based definitions {#DD-s2}\n\nStray paragraph.\n")  # fmt: skip
    assert any("Para block outside any clause" in p for p in run(copy, context).problems)


def test_clause_numbering(copy: Path, context) -> None:
    edit(copy / "source" / "DD" / "v1.md", "{.clause #DD-3.2}", "{.clause #DD-3.9}")
    assert any("clause DD-3.9 (3.2) should be DD-3.2" in p for p in run(copy, context).problems)


def test_broken_cross_reference(copy: Path, context) -> None:
    edit(copy / "source" / "PW-DIS-OWN" / "v1.md", "(#DD-3.3)", "(#DD-9.9)")
    assert any("broken link #DD-9.9" in p for p in run(copy, context).problems)


def test_source_not_in_catalog(copy: Path, context) -> None:
    (copy / "source" / "PW-DIS-OWN" / "v3.md").write_text("---\n---\n", encoding="utf-8")
    assert any("v3.md: not in catalog.csv" in p for p in run(copy, context).problems)


def test_gold_concept_must_exist_or_be_proposed(copy: Path, context) -> None:
    gold = copy / "gold" / "clause_concepts.csv"
    edit(
        gold, "DD,1,DD-3.2,proposed:TotalDisability,DEFINES", "DD,1,DD-3.2,TotalDisability,DEFINES"
    )
    edit(gold, "DD,1,DD-2.1,OwnOccupation,DEFINES", "DD,1,DD-2.1,proposed:OwnOccupation,DEFINES")
    problems = run(copy, context).problems
    assert any("TotalDisability is not an ontology class" in p for p in problems)
    assert any("proposed:OwnOccupation exists in the ontology" in p for p in problems)


def test_gold_must_point_at_a_real_clause(copy: Path, context) -> None:
    edit(copy / "gold" / "clause_concepts.csv",
         "PW-DIS-OWN,2,PW-DIS-OWN-3.4,", "PW-DIS-OWN,1,PW-DIS-OWN-3.4,")  # fmt: skip
    assert any(
        "no clause PW-DIS-OWN-3.4 in PW-DIS-OWN v1" in p for p in run(copy, context).problems
    )


def test_shared_document_needs_a_product_for_every_clause(copy: Path, context) -> None:
    edit(
        copy / "gold" / "clause_products.csv",
        "DD,1,DD-3.4,PR_DIS_OWN\nDD,1,DD-3.4,PR_DIS_ANY\n",
        "",
    )
    assert any(
        "clauses without a product link: ['DD-3.4']" in p for p in run(copy, context).problems
    )


# ---- CLI -----------------------------------------------------------------------------------


def test_cli_corpus_validate(tmp_path: Path, copy: Path, capsys) -> None:
    env = ["--env-file", str(tmp_path / "none.env"), "--log-level", "WARNING"]
    data = [
        "--data-dir",
        str(REPO / "data"),
        "--ontology",
        str(REPO / "ontology" / "insuregraph.owl"),
    ]
    assert main([*env, "corpus", "validate", "--corpus", str(CORPUS), *data]) == EXIT_OK
    out = capsys.readouterr().out
    assert "12 document version(s), 139 clauses" in out
    assert "coverage PR_DIS_OWN: PW-DIS-OWN v1=29, PW-DIS-OWN v2=37" in out
    edit(
        copy / "catalog.csv",
        "PR_DIS_OWN,2022-01-01,,source/PW-DIS-OWN/v2",
        "PR_DIS_OWN,2022-02-01,,source/PW-DIS-OWN/v2",
    )
    assert main([*env, "corpus", "validate", "--corpus", str(copy), *data]) == EXIT_DATA_INVALID
