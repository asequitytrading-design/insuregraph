"""Tests for query-time entity resolution and graph context (Milestone 13a)."""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest

from insuregraph.cli import main
from insuregraph.rag import graph_context as gc
from insuregraph.rag.access import STAFF
from insuregraph.rag.entities import DocumentEntry, Lexicon, ProductEntry, normalise, resolve
from insuregraph.rag.graph_context import GraphContext, build_context, money, percent

LEX = Lexicon(
    products=(
        ProductEntry("PR_CI_PLUS", "Critical Illness Plus", "CRITICAL_ILLNESS"),
        ProductEntry("PR_DIS_ANY", "Disability Any Occupation", "DISABILITY"),
        ProductEntry("PR_DIS_OWN", "Disability Own Occupation", "DISABILITY"),
        ProductEntry("PR_WHOLE", "Whole Life", "LIFE"),
    ),
    documents=(
        DocumentEntry("BR-CI-PLUS", "brochure", ("PR_CI_PLUS",)),
        DocumentEntry("CG", "claim_guidelines", ("PR_CI_PLUS", "PR_DIS_OWN", "PR_WHOLE")),
        DocumentEntry("PW-CI-PLUS", "policy_wording", ("PR_CI_PLUS",)),
        DocumentEntry("PW-DIS-OWN", "policy_wording", ("PR_DIS_OWN",)),
    ),
)


# ---- entity resolution ---------------------------------------------------------------------


def test_ids_are_found_by_pattern_and_unknown_product_ids_ignored() -> None:
    r = resolve("Claims of POL00333, CLM00012 and CUST0001 under PR_NOPE?", LEX)
    assert (r.policies, r.claims, r.customers, r.products) == (
        ("POL00333",),
        ("CLM00012",),
        ("CUST0001",),
        (),
    )
    assert "product PR_NOPE: unknown ID, ignored" in r.notes


def test_a_document_needs_a_kind_word_and_a_product() -> None:
    r = resolve("Which exclusions in the critical-illness wording changed between "
                "versions 1 and 2?", LEX)  # fmt: skip
    assert (r.products, r.documents, r.versions) == (("PR_CI_PLUS",), ("PW-CI-PLUS",), (1, 2))
    assert r.anchored


def test_a_type_shared_by_two_products_is_reported_not_guessed() -> None:
    r = resolve("What evidence in the policy wording describes own-occupation disability?", LEX)
    assert not r.anchored  # → vector fallback (decision 3a)
    assert "ambiguous: DISABILITY fits PR_DIS_ANY, PR_DIS_OWN" in r.notes


def test_definition_is_a_concept_not_the_definitions_document() -> None:
    r = resolve("Which disability definition applies to policy POL00333?", LEX)
    assert r.documents == () and r.policies == ("POL00333",)


@pytest.mark.parametrize(
    ("question", "expected"),
    [("Whole Life policies", ("PR_WHOLE",)), ("the brochure for critical illness", ()),
     ("whole-life", ("PR_WHOLE",))],
)  # fmt: skip
def test_product_names_match_on_word_boundaries(question: str, expected: tuple) -> None:
    assert resolve(question, LEX).products[: len(expected)] == expected


def test_claim_guidelines_resolve_without_a_product_when_unique() -> None:
    r = resolve("What do the claim guidelines say about notice?", LEX)
    assert r.documents == ("CG",)


def test_portfolio_questions_resolve_nothing() -> None:
    assert not resolve("Which customers hold more than one policy?", LEX).anchored


def test_normalise_treats_hyphens_and_case_alike() -> None:
    assert normalise("Critical-Illness  WORDING") == "critical illness wording"


# ---- formatting ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("minor", "expected"),
    [(253111362, "INR 2,531,113.62"), (5, "INR 0.05"), (-150, "INR -1.50"), (None, "unknown")],
)
def test_money_is_exact(minor: int | None, expected: str) -> None:
    assert money(minor, "INR") == expected


def test_percent_from_basis_points() -> None:
    assert (percent(5369), percent(10000), percent(None)) == ("53.69%", "100.00%", "unknown")


# ---- graph context with a fake driver ------------------------------------------------------

POLICY_ROW = {
    "policy_id": "POL00333", "status": "ACTIVE", "issue_date": dt.date(2017, 2, 17),
    "face_minor": 340000000, "premium_minor": 3693038, "currency": "INR",
    "product_id": "PR_DIS_OWN", "product_name": "Disability Own Occupation",
    "product_type": "DISABILITY", "holder_id": "CUST0350", "holder_first": "Priya",
    "holder_last": "Sharma", "insured_id": "CUST0350", "insured_first": "Priya",
    "insured_last": "Sharma", "version_key": "PW-DIS-OWN@1",
    "version_title": "Disability Own Occupation: Policy Wording",
    "effective_from": dt.date(2017, 1, 1), "effective_to": dt.date(2021, 12, 31),
}  # fmt: skip
DOC_ROWS = [
    {"version_key": f"PW-CI-PLUS@{v}", "version": v, "title": "Critical Illness Plus: Policy "
     "Wording", "effective_from": dt.date(2017 if v == 1 else 2022, 1, 1),
     "effective_to": dt.date(2021, 12, 31) if v == 1 else None}
    for v in (1, 2)
]  # fmt: skip
DIFF_ROWS = [
    {"clause_id": "PW-CI-PLUS-5.5", "title": "Hazardous activities", "section": 5,
     "section_title": "What we do not cover", "new_key": "PW-CI-PLUS@2#PW-CI-PLUS-5.5",
     "old_key": None, "change": "added"},
    {"clause_id": "PW-CI-PLUS-5.2", "title": "Pre-existing conditions", "section": 5,
     "section_title": "What we do not cover", "new_key": "PW-CI-PLUS@2#PW-CI-PLUS-5.2",
     "old_key": "PW-CI-PLUS@1#PW-CI-PLUS-5.2", "change": "changed"},
]  # fmt: skip


class FakeDriver:
    def __init__(self, answers: dict[str, list[dict[str, Any]]]) -> None:
        self.answers, self.queries = answers, []

    def execute_query(self, query: str, parameters_=None, **_: Any):
        self.queries.append(query)
        for name, rows in self.answers.items():
            if query == getattr(gc, name):
                return rows, None, None
        return [], None, None


def test_a_policy_fixes_the_governing_version_and_every_fact_has_a_path() -> None:
    own = [{**row, "version_key": row["version_key"].replace("CI-PLUS", "DIS-OWN")}
           for row in DOC_ROWS]  # fmt: skip
    driver = FakeDriver({"POLICY": [POLICY_ROW], "DOCUMENT": own})
    r = resolve("Which disability definition applies to policy POL00333 (a PR_DIS_OWN "
                "policy), per the wording in force?", LEX)  # fmt: skip
    ctx = build_context(driver, "db", r, principal=STAFF)
    assert ctx.scope == ["PW-DIS-OWN@1"]
    assert "GOVERNED_BY" in ctx.scope_reason
    governed = next(f for f in ctx.facts if "governed by" in f.text)
    assert "2017-02-17 falls within it" in governed.text
    assert governed.path.endswith("-[:GOVERNED_BY]->(:DocumentVersion {key: 'PW-DIS-OWN@1'})")
    assert [f.fid for f in ctx.facts] == [f"G{i}" for i in range(1, len(ctx.facts) + 1)]
    assert all(f.path for f in ctx.facts)
    assert "the policy already fixes its version" in " ".join(ctx.notes)
    assert "Priya Sharma (CUST0350) (the policyholder)" in " ".join(f.text for f in ctx.facts)


def test_no_personal_details_beyond_id_and_name_are_queried() -> None:
    for query in (gc.POLICY, gc.CUSTOMER, gc.BENEFICIARIES):
        for prop in ("date_of_birth", "annual_income", "occupation", "email", "phone", "city"):
            assert prop not in query, (prop, query[:40])


def test_a_version_diff_runs_only_when_two_versions_are_named() -> None:
    driver = FakeDriver({"DOCUMENT": DOC_ROWS, "VERSION_DIFF": DIFF_ROWS})
    named = build_context(driver, "db", resolve(
        "Which exclusions in the critical-illness wording changed between versions 1 and 2?",
        LEX), principal=STAFF)  # fmt: skip
    assert named.scope == ["PW-CI-PLUS@1", "PW-CI-PLUS@2"]
    texts = [f.text for f in named.facts]
    assert texts[-2].startswith("PW-CI-PLUS-5.2 'Pre-existing conditions'")  # sorted by clause
    assert "was added in PW-CI-PLUS@2" in texts[-1]
    assert not any(f.text.startswith("Product ") for f in named.facts)  # no repetition
    driver.queries.clear()
    build_context(
        driver, "db", resolve("What does the critical-illness wording cover?", LEX), principal=STAFF
    )
    assert gc.VERSION_DIFF not in driver.queries


def test_missing_entities_are_noted_and_leave_no_scope() -> None:
    ctx = build_context(
        FakeDriver({}), "db", resolve("Who is insured under POL99999?", LEX), principal=STAFF
    )
    assert ctx.facts == [] and ctx.scope == []
    assert ctx.notes == ["policy POL99999: not found for this principal"]
    assert ctx.scope_reason.startswith("none")


def test_beneficiary_totals_and_empty_claims_are_facts_too() -> None:
    ctx = GraphContext(resolve("POL00001", LEX))
    gc.add_claims(ctx, "POL00001", [])
    gc.add_beneficiaries(ctx, "POL00001", [
        {"beneficiary_id": "BEN00001", "name": "A", "relationship": "Child",
         "allocation_bp": 5369, "customer_id": "CUST0297"},
        {"beneficiary_id": "BEN00002", "name": "B", "relationship": "Parent",
         "allocation_bp": 4631, "customer_id": None}])  # fmt: skip
    texts = [f.text for f in ctx.facts]
    assert texts[0] == "Policy POL00001 has no claims"
    assert texts[-1] == "The 2 beneficiary allocations of POL00001 total 100.00%"


def test_rag_context_help(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["rag", "context", "--help"])
    assert exc.value.code == 0 and "question" in capsys.readouterr().out
