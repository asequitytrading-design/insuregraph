"""Typed, immutable records for the five source entities.

Each model mirrors one CSV file. Field order equals the CSV column order, and field names equal
the CSV headers — a test enforces that these stay aligned with ``profiling.SPECS``.

Model configuration (shared by all records):
- ``strict=True``     — no implicit coercion; conversions happen only in our BeforeValidators.
- ``frozen=True``     — records are immutable values, safe to share and hash.
- ``extra="forbid"``  — an unexpected column is an error, not silently ignored.

Only *record-level* rules live here (things one row can decide on its own). Rules that need
other tables — foreign keys, claim date vs policy issue date, policyholder age, allocation
totals — are dataset-level and live in ``insuregraph.profiling``.
"""

from __future__ import annotations

from decimal import Decimal
from typing import ClassVar, Self

from pydantic import BaseModel, ConfigDict, model_validator

from insuregraph.domain.types import (
    BeneficiaryId,
    ClaimId,
    ClaimStatus,
    ClaimStatusField,
    ClaimTypeField,
    CurrencyField,
    CustomerId,
    CustomerStatusField,
    IsoDate,
    Money,
    Percentage,
    PolicyId,
    PolicyStatusField,
    ProductId,
    ProductTypeField,
    RelationshipField,
    StrictBool,
    Text,
    WholeAmount,
)


class Record(BaseModel):
    """Base for all source records."""

    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")

    #: Name of the primary-key field; used by readers for duplicate detection and error messages.
    primary_key: ClassVar[str]

    @property
    def key(self) -> str:
        return str(getattr(self, self.primary_key))


class Customer(Record):
    """A person in the customer master. May play policyholder, insured and beneficiary roles."""

    primary_key: ClassVar[str] = "customer_id"

    customer_id: CustomerId
    first_name: Text
    last_name: Text
    date_of_birth: IsoDate
    email: Text
    phone: Text
    city: Text
    state: Text
    country: Text
    occupation: Text
    annual_income: WholeAmount
    customer_status: CustomerStatusField
    consent_marketing: StrictBool

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}"


class Product(Record):
    primary_key: ClassVar[str] = "product_id"

    product_id: ProductId
    product_name: Text
    product_type: ProductTypeField
    description: Text


class Policy(Record):
    """A contract. Policyholder (owner) and insured are separate roles that may differ."""

    primary_key: ClassVar[str] = "policy_id"

    policy_id: PolicyId
    policy_status: PolicyStatusField
    issue_date: IsoDate
    face_amount: Money
    annual_premium: Money
    product_id: ProductId
    policyholder_customer_id: CustomerId
    insured_customer_id: CustomerId
    currency: CurrencyField


class Claim(Record):
    primary_key: ClassVar[str] = "claim_id"

    claim_id: ClaimId
    policy_id: PolicyId
    claim_type: ClaimTypeField
    claim_status: ClaimStatusField
    submitted_date: IsoDate
    requested_amount: Money
    paid_amount: Money
    currency: CurrencyField

    @model_validator(mode="after")
    def _payment_rules(self) -> Self:
        """Record-level payment rules from ADR-0001 (simplified lifecycle)."""
        if self.paid_amount > self.requested_amount:
            raise ValueError(
                f"paid_amount {self.paid_amount} exceeds requested_amount {self.requested_amount}"
            )
        if self.claim_status is ClaimStatus.PAID and self.paid_amount == Decimal(0):
            raise ValueError("claim_status PAID requires paid_amount > 0")
        if self.claim_status is not ClaimStatus.PAID and self.paid_amount != Decimal(0):
            raise ValueError(
                f"claim_status {self.claim_status} requires paid_amount 0 "
                f"(got {self.paid_amount}); only PAID claims carry a payment"
            )
        return self


class Beneficiary(Record):
    """A beneficiary *designation*: a customer named on a policy with an allocation share."""

    primary_key: ClassVar[str] = "beneficiary_id"

    beneficiary_id: BeneficiaryId
    policy_id: PolicyId
    customer_id: CustomerId
    beneficiary_name: Text
    relationship_to_insured: RelationshipField
    allocation_pct: Percentage

    @model_validator(mode="after")
    def _positive_allocation(self) -> Self:
        if self.allocation_pct == Decimal(0):
            raise ValueError("allocation_pct must be greater than 0")
        return self


#: CSV file stem -> record model, in load order (parents before children).
MODELS: dict[str, type[Record]] = {
    "customers": Customer,
    "products": Product,
    "policies": Policy,
    "claims": Claim,
    "beneficiaries": Beneficiary,
}
