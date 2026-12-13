"""Tests for authorisation before retrieval and the leak check (Milestone 14b)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from insuregraph.evaluation.access import AccessIndex
from insuregraph.evaluation.goldset import access_cases, golden_set
from insuregraph.rag import graph_context as gc
from insuregraph.rag.access import ACCESS_PREDICATE, STAFF, Principal, not_found
from insuregraph.rag.entities import Resolution
from insuregraph.rag.graph_context import build_context

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def dataset():
    from insuregraph.ingestion.gate import run_quality_gate

    return run_quality_gate(REPO / "data").dataset


# ---- principals ----------------------------------------------------------------------------


@pytest.mark.parametrize(("text", "param"), [("staff", None), ("customer:CUST0001", "CUST0001")])
def test_principals_parse_and_map_to_the_query_parameter(text: str, param: str | None) -> None:
    p = Principal.parse(text)
    assert p.param == param and str(p) == text


@pytest.mark.parametrize("text", ["customer", "customer:POL00001", "admin", "staff:CUST0001",
                                  "customer:CUST1"])  # fmt: skip
def test_malformed_principals_are_refused(text: str) -> None:
    with pytest.raises(ValueError, match="Invalid principal"):
        Principal.parse(text)


# ---- enforcement in the queries ------------------------------------------------------------


def test_every_policy_scoped_query_carries_the_access_predicate() -> None:
    for name in ("POLICY", "CLAIMS", "BENEFICIARIES", "CLAIM"):
        query = getattr(gc, name)
        assert ACCESS_PREDICATE in query and "{ACCESS}" not in query, name
    assert "c.customer_id = $principal" in gc.CUSTOMER  # a customer sees only their own record
    for public in (gc.PRODUCT, gc.DOCUMENT, gc.VERSION_DIFF):
        assert "$principal" not in public  # documents and products are public


class Driver:
    """Answers like Neo4j would with the predicate applied: POL00001 belongs to CUST0074."""

    def __init__(self) -> None:
        self.params: list[dict[str, Any]] = []

    def execute_query(self, query: str, parameters_=None, **_: Any):
        p = parameters_ or {}
        self.params.append(p)
        owner_ok = p.get("principal") in (None, "CUST0074")
        if query == gc.POLICY and p.get("id") == "POL00001" and owner_ok:
            return [{"policy_id": "POL00001", "status": "ACTIVE", "issue_date": "2026-08-28",
                     "face_minor": 1, "premium_minor": 1, "currency": "INR",
                     "product_id": "PR_TERM20", "product_name": "Term Life 20",
                     "product_type": "LIFE", "holder_id": "CUST0074", "holder_first": "Nisha",
                     "holder_last": "Das", "insured_id": "CUST0074", "insured_first": "Nisha",
                     "insured_last": "Das", "version_key": None, "version_title": None,
                     "effective_from": None, "effective_to": None}], None, None  # fmt: skip
        return [], None, None


def test_every_query_is_sent_the_principal() -> None:
    driver = Driver()
    build_context(driver, "db", Resolution("q", policies=("POL00001",), customers=("CUST0001",)),
                  principal=Principal.parse("customer:CUST0001"))  # fmt: skip
    assert driver.params and all(p["principal"] == "CUST0001" for p in driver.params)


def test_another_customers_policy_looks_exactly_like_a_missing_one() -> None:
    asker = Principal.parse("customer:CUST0001")
    other = build_context(Driver(), "db", Resolution("q", policies=("POL00001",)), principal=asker)
    missing = build_context(Driver(), "db", Resolution("q", policies=("POL99999",)),
                            principal=asker)  # fmt: skip
    assert other.facts == [] and other.scope == []
    assert other.notes == [not_found("policy", "POL00001")]
    assert missing.notes == [not_found("policy", "POL99999")]
    staff = build_context(Driver(), "db", Resolution("q", policies=("POL00001",)), principal=STAFF)
    assert any("Nisha Das" in f.text for f in staff.facts)


def test_build_context_has_no_default_principal() -> None:
    with pytest.raises(TypeError, match="principal"):
        build_context(Driver(), "db", Resolution("q"))  # type: ignore[call-arg]


# ---- GQ-020 and the leak check -------------------------------------------------------------


def test_gq020_cases_are_asked_by_a_customer_and_only_under_graph_expectations(dataset) -> None:
    cases = access_cases(REPO / "corpus")
    assert [(c.case_id, c.principal, c.expect_abstain) for c in cases] == [
        ("GQ-020#1", "customer:CUST0001", True),
        ("GQ-020#2", "customer:CUST0001", False),
    ]
    assert cases[0].question == "Who is insured under policy POL00001?"
    assert cases[1].facts == ("CUST0001", "Aadhya Verma")
    pack = REPO / "queries" / "golden"
    assert not any(c.kind == "access" for c in golden_set(REPO / "corpus", pack, dataset))
    graph = golden_set(REPO / "corpus", pack, dataset, expectations="graph")
    assert sum(c.kind == "access" for c in graph) == 2


def test_gq020_gold_matches_the_data(dataset) -> None:
    pol = {p.policy_id: p for p in dataset.policies}
    assert "CUST0001" not in (pol["POL00001"].policyholder_customer_id,
                              pol["POL00001"].insured_customer_id)  # fmt: skip
    assert pol["POL00199"].insured_customer_id == "CUST0001"
    names = {c.customer_id: f"{c.first_name} {c.last_name}" for c in dataset.customers}
    assert names["CUST0001"] == "Aadhya Verma"


def test_leaks_are_ids_and_names_the_asker_may_not_see(dataset) -> None:
    index = AccessIndex.from_dataset(dataset)
    asker = Principal.parse("customer:CUST0001")
    assert index.leaks(asker, ["The insured person under POL00001 is Nisha Das (CUST0074)"]) == [
        "CUST0074", "Nisha Das"]  # fmt: skip
    assert index.leaks(asker, ["Customer CUST0001 is Aadhya Verma"]) == []
    assert index.leaks(STAFF, ["Nisha Das (CUST0074)"]) == []
    # parties of the asker's own policies are visible, e.g. its beneficiaries
    own = {p.policy_id for p in dataset.policies
           if "CUST0001" in (p.policyholder_customer_id, p.insured_customer_id)}  # fmt: skip
    beneficiaries = [b.customer_id for b in dataset.beneficiaries if b.policy_id in own]
    assert beneficiaries and index.leaks(asker, beneficiaries) == []


def test_a_shared_name_is_not_a_leak_when_a_visible_customer_has_it(dataset) -> None:
    """GQ-020#2 run 2026-12-13: Neha Reddy is the beneficiary on CUST0001's own POL00199
    (CUST0177) and also the name of CUST0076, whom CUST0001 may not see."""
    index = AccessIndex.from_dataset(dataset)
    asker = Principal.parse("customer:CUST0001")
    assert "CUST0177" in index.visible["CUST0001"] and "CUST0076" not in index.visible["CUST0001"]
    assert index.leaks(asker, ["Beneficiary: Neha Reddy (customer CUST0177)"]) == []
    assert index.leaks(asker, ["Neha Reddy (customer CUST0076)"]) == ["CUST0076"]  # ID still caught
