"""Tests for gold completeness and the document golden questions (Milestone 7d)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from insuregraph.corpus.questions import PolicyFacts, load_questions, validate_questions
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
        {p.policy_id: PolicyFacts(p.product_id, p.issue_date) for p in policies},
    )


def check(corpus: Path, context) -> list[str]:
    products, dates, kinds, index = context
    report = validate_corpus(corpus, products, dates, kinds)
    return report.problems + validate_questions(corpus, report, index)[2]


@pytest.fixture
def copy(tmp_path: Path) -> Path:
    dst = tmp_path / "corpus"
    shutil.copytree(CORPUS, dst)
    return dst


def edit_questions(corpus: Path, change) -> None:
    path = corpus / "gold" / "document_questions.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    change({q["id"]: q for q in data["questions"]})
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


# ---- the real gold ------------------------------------------------------------------------------


def test_gold_is_complete_and_questions_are_consistent(context) -> None:
    products, dates, kinds, index = context
    report = validate_corpus(CORPUS, products, dates, kinds)
    n_questions, n_cases, problems = validate_questions(CORPUS, report, index)
    assert report.problems == [] and problems == []
    assert (n_questions, n_cases) == (5, 8)


def test_version_aware_cases_use_both_versions() -> None:
    q = {x["id"]: x for x in load_questions(CORPUS)["questions"]}
    versions = {c["evidence"][0]["version"] for c in q["GQ-016"]["cases"]}
    assert versions == {1, 2}  # one case per wording version
    assert q["GQ-019"]["cases"][0]["abstain"] is True


# ---- one defect at a time ------------------------------------------------------------------------


def test_citing_the_wrong_version_for_the_issue_date(copy: Path, context) -> None:
    """The brochure-style mistake: a 2017 policy answered from the 2022 wording."""

    def change(q):
        case = q["GQ-017"]["cases"][0]  # POL00255, issued 2017
        case["evidence"] = [{"doc_id": "PW-DIS-OWN", "version": 2, "clause_id": "PW-DIS-OWN-4.1"}]

    edit_questions(copy, change)
    problems = check(copy, context)
    assert any("POL00255 issued 2017-04-12 is governed by PW-DIS-OWN v[1], not v2" in p
               for p in problems)  # fmt: skip
    assert any("fact '90 days' is not in any cited clause" in p for p in problems)


def test_wrong_product_wording(copy: Path, context) -> None:
    def change(q):
        q["GQ-017"]["cases"][1]["evidence"] = [
            {"doc_id": "PW-DIS-OWN", "version": 2, "clause_id": "PW-DIS-OWN-4.1"}
        ]

    edit_questions(copy, change)
    assert any("PW-DIS-OWN is not a wording of PR_DIS_ANY (POL00036)" in p
               for p in check(copy, context))  # fmt: skip


def test_fact_must_be_in_the_evidence(copy: Path, context) -> None:
    def change(q):
        q["GQ-018"]["cases"][0]["facts"].append("12 months")

    edit_questions(copy, change)
    assert any("fact '12 months' is not in any cited clause" in p for p in check(copy, context))


def test_abstention_must_really_have_no_evidence(copy: Path, context) -> None:
    def change(q):
        q["GQ-019"]["cases"][0]["absent_terms"] = ["waiting period"]

    edit_questions(copy, change)
    assert any("'waiting period' does occur in the corpus" in p for p in check(copy, context))


def test_required_questions(copy: Path, context) -> None:
    path = copy / "gold" / "document_questions.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["questions"] = [x for x in data["questions"] if x["id"] != "GQ-018"]
    path.write_text(json.dumps(data), encoding="utf-8")
    assert any("missing ['GQ-018']" in p for p in check(copy, context))


def test_unknown_evidence_clause(copy: Path, context) -> None:
    def change(q):
        q["GQ-015"]["cases"][0]["evidence"].append(
            {"doc_id": "DD", "version": 1, "clause_id": "DD-9.9"}
        )

    edit_questions(copy, change)
    assert any("no clause DD-9.9 in DD v1" in p for p in check(copy, context))


# ---- gold completeness -----------------------------------------------------------------------


def _drop_line(path: Path, line: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert text.count(line + "\n") == 1, line
    path.write_text(text.replace(line + "\n", ""), encoding="utf-8")


def test_clause_without_concept_or_reason(copy: Path, context) -> None:
    _drop_line(
        copy / "gold" / "clause_concepts.csv", "PW-TERM20,1,PW-TERM20-3.2,proposed:Revival,DEFINES"
    )
    assert any("PW-TERM20 v1 PW-TERM20-3.2: no concept link and not in gold/unannotated.csv" in p
               for p in check(copy, context))  # fmt: skip


def test_clause_cannot_be_both_annotated_and_skipped(copy: Path, context) -> None:
    path = copy / "gold" / "unannotated.csv"
    path.write_text(path.read_text(encoding="utf-8") + "DD,1,DD-2.1,not needed\n", encoding="utf-8")
    assert any("DD-2.1 has concept links; remove it here" in p for p in check(copy, context))
