"""Tests for strict field types and record models."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from insuregraph.domain.models import MODELS, Beneficiary, Claim, Customer, Policy
from insuregraph.domain.types import ClaimStatus, PolicyStatus, parse_decimal
from insuregraph.profiling import SPECS

CUSTOMER = {
    "customer_id": "CUST0001", "first_name": "Asha", "last_name": "Rao",
    "date_of_birth": "1980-01-15", "email": "c1@example.test", "phone": "+91-9000000001",
    "city": "Pune", "state": "Maharashtra", "country": "India", "occupation": "Engineer",
    "annual_income": "1200000", "customer_status": "ACTIVE", "consent_marketing": "false",
}  # fmt: skip
POLICY = {
    "policy_id": "POL00001", "policy_status": "ACTIVE", "issue_date": "2020-01-01",
    "face_amount": "1000000.00", "annual_premium": "5000.50", "product_id": "PR_TERM20",
    "policyholder_customer_id": "CUST0001", "insured_customer_id": "CUST0002", "currency": "INR",
}  # fmt: skip
CLAIM = {
    "claim_id": "CLM00001", "policy_id": "POL00001", "claim_type": "DEATH",
    "claim_status": "PAID", "submitted_date": "2021-06-01", "requested_amount": "100.00",
    "paid_amount": "100.00", "currency": "INR",
}  # fmt: skip
BENEFICIARY = {
    "beneficiary_id": "BEN00001", "policy_id": "POL00001", "customer_id": "CUST0002",
    "beneficiary_name": "Ravi Rao", "relationship_to_insured": "Spouse", "allocation_pct": "100.00",
}  # fmt: skip


def failing_fields(model: type, row: dict[str, Any]) -> set[str]:
    with pytest.raises(ValidationError) as exc:
        model.model_validate(row)
    return {".".join(map(str, e["loc"])) or "<record>" for e in exc.value.errors()}


# ---- typed conversion ----------------------------------------------------------------


def test_valid_rows_become_typed_values() -> None:
    c = Customer.model_validate(CUSTOMER)
    p = Policy.model_validate(POLICY)
    assert c.date_of_birth == date(1980, 1, 15)
    assert c.annual_income == 1200000 and c.consent_marketing is False
    assert p.annual_premium == Decimal("5000.50") and p.policy_status is PolicyStatus.ACTIVE
    assert p.policy_id == "POL00001" and p.key == "POL00001"


def test_records_are_immutable() -> None:
    p = Policy.model_validate(POLICY)
    with pytest.raises(ValidationError):
        p.policy_status = PolicyStatus.LAPSED  # type: ignore[misc]


def test_policyholder_and_insured_are_independent_roles() -> None:
    p = Policy.model_validate(POLICY)
    assert p.policyholder_customer_id != p.insured_customer_id


# ---- no silent coercion: each value below is accepted by Pydantic's *lax* mode -----------


@pytest.mark.parametrize(
    ("model", "base", "field", "value"),
    [
        (Policy, POLICY, "issue_date", "1577836800"),  # unix timestamp
        (Policy, POLICY, "issue_date", "2020-1-1"),
        (Policy, POLICY, "issue_date", "2023-02-29"),
        (Policy, POLICY, "face_amount", "1e6"),  # scientific notation
        (Policy, POLICY, "face_amount", " 100.00"),  # padding
        (Policy, POLICY, "face_amount", "1,000.00"),
        (Policy, POLICY, "face_amount", "-1.00"),
        (Policy, POLICY, "face_amount", "1.001"),  # > 2 dp
        (Policy, POLICY, "face_amount", 1000.0),  # binary float
        (Policy, POLICY, "policy_status", "active"),  # case matters
        (Policy, POLICY, "policy_status", "DORMANT"),
        (Policy, POLICY, "policy_id", "POL1"),
        (Policy, POLICY, "policy_id", 1),  # ID must be text, not int
        (Policy, POLICY, "currency", "USD"),
        (Customer, CUSTOMER, "consent_marketing", "yes"),
        (Customer, CUSTOMER, "consent_marketing", "False"),
        (Customer, CUSTOMER, "annual_income", "12.5"),
        (Customer, CUSTOMER, "annual_income", "-1"),
        (Customer, CUSTOMER, "first_name", ""),
        (Customer, CUSTOMER, "city", "Pune "),
        (Beneficiary, BENEFICIARY, "allocation_pct", "100.01"),
        (Beneficiary, BENEFICIARY, "allocation_pct", "0.00"),
    ],
)
def test_invalid_value_is_rejected(
    model: type, base: dict[str, Any], field: str, value: Any
) -> None:
    fields = failing_fields(model, {**base, field: value})
    assert field in fields or "<record>" in fields


def test_unexpected_and_missing_columns_are_rejected() -> None:
    assert "nickname" in failing_fields(Customer, {**CUSTOMER, "nickname": "A"})
    row = dict(CUSTOMER)
    del row["email"]
    assert "email" in failing_fields(Customer, row)


@pytest.mark.parametrize("value", ["1e3", "NaN", "Infinity", "+5", ".5", "5.", "1_000", ""])
def test_parse_decimal_rejects_non_plain_notation(value: str) -> None:
    assert parse_decimal(value) is None


# ---- record-level business rules (ADR-0001) -------------------------------------------


@pytest.mark.parametrize("status", [s for s in ClaimStatus if s is not ClaimStatus.PAID])
def test_non_paid_claim_requires_zero_payment(status: ClaimStatus) -> None:
    assert Claim.model_validate({**CLAIM, "claim_status": status.value, "paid_amount": "0.00"})
    assert failing_fields(Claim, {**CLAIM, "claim_status": status.value}) == {"<record>"}


def test_paid_claim_requires_positive_payment() -> None:
    assert failing_fields(Claim, {**CLAIM, "paid_amount": "0.00"}) == {"<record>"}


def test_paid_must_not_exceed_requested() -> None:
    assert failing_fields(Claim, {**CLAIM, "paid_amount": "100.01"}) == {"<record>"}


# ---- one contract, two representations: models must match profiling.SPECS --------------


@pytest.mark.parametrize("name", list(MODELS))
def test_model_matches_profiling_spec(name: str) -> None:
    model, spec = MODELS[name], SPECS[name]
    assert tuple(model.model_fields) == spec.columns
    assert model.primary_key == spec.primary_key
    for column, allowed in spec.vocab.items():
        enum_cls = model.model_fields[column].annotation
        assert {m.value for m in enum_cls} == allowed, column  # type: ignore[union-attr]
