"""Strict field types for the data contract.

Why this module exists: Pydantic's default ("lax") mode converts strings generously —
"1704412800" becomes a date, "yes"/"off" become booleans, " 12.5 " becomes a Decimal. That is
silent coercion, which the project rules forbid. Models therefore run in *strict* mode, and each
field type below attaches a ``BeforeValidator`` that converts CSV text with our own strict
parser — or raises ``ValueError`` with an actionable message.

Each type is an ``Annotated[...]`` alias, so it reads like a normal type hint in a model:

    issue_date: IsoDate
    face_amount: Money
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Annotated, Any, TypeVar

from pydantic import BeforeValidator

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# --------------------------------------------------------------------------------------
# Pure parsers (no Pydantic) — also used by insuregraph.profiling
# --------------------------------------------------------------------------------------


def parse_iso_date(value: str) -> date | None:
    """Parse strictly as YYYY-MM-DD. Rejects '2024-1-5', '05/01/2024', timestamps, etc."""
    if not ISO_DATE_RE.match(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:  # e.g. 2024-02-30
        return None


PLAIN_DECIMAL_RE = re.compile(r"^-?\d+(\.\d+)?$")


def parse_decimal(value: str) -> Decimal | None:
    """Parse plain decimal text ('1234', '-5', '12.50') as Decimal (never float).

    Rejects anything Decimal() would accept but a data contract should not: scientific
    notation ('1e3'), 'NaN'/'Infinity', '+5', '.5', '5.', separators ('1,000') and padding.
    Returns None if invalid.
    """
    if not PLAIN_DECIMAL_RE.match(value):
        return None
    try:
        return Decimal(value)
    except InvalidOperation:  # pragma: no cover — regex already guarantees valid syntax
        return None


def decimal_places(d: Decimal) -> int:
    exponent = d.as_tuple().exponent
    return -exponent if isinstance(exponent, int) and exponent < 0 else 0


# --------------------------------------------------------------------------------------
# BeforeValidators: str -> typed value, or ValueError. Non-str input passes through so that
# already-typed values (e.g. date objects in tests) are checked by Pydantic strict mode.
# --------------------------------------------------------------------------------------


def _no_padding(value: str) -> str:
    if value != value.strip():
        raise ValueError(f"{value!r} has leading/trailing whitespace")
    return value


def _to_date(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    parsed = parse_iso_date(_no_padding(value))
    if parsed is None:
        raise ValueError(f"{value!r} is not a valid ISO-8601 date (YYYY-MM-DD)")
    return parsed


def _decimal_validator(max_places: int, upper: Decimal | None = None) -> Callable[[Any], Any]:
    def validate(value: Any) -> Any:
        if isinstance(value, float):
            raise ValueError("floats are not accepted for money; pass a str or Decimal")
        d = parse_decimal(_no_padding(value)) if isinstance(value, str) else value
        if not isinstance(d, Decimal) or not d.is_finite():
            raise ValueError(f"{value!r} is not a decimal number")
        if d < 0:
            raise ValueError(f"{value} must not be negative")
        if decimal_places(d) > max_places:
            raise ValueError(f"{value} has more than {max_places} decimal places")
        if upper is not None and d > upper:
            raise ValueError(f"{value} exceeds {upper}")
        return d

    return validate


def _to_whole_number(value: Any) -> Any:
    if isinstance(value, str):
        if not value.isdigit():  # rejects '', '-1', '1.0', ' 1', '1e3'
            raise ValueError(f"{value!r} is not a non-negative whole number")
        return int(value)
    return value


def _to_bool(value: Any) -> Any:
    if isinstance(value, str):
        if value == "true":
            return True
        if value == "false":
            return False
        raise ValueError(f"{value!r} is not exactly 'true' or 'false'")
    return value


def _matches(pattern: str, what: str) -> Callable[[Any], Any]:
    regex = re.compile(pattern)

    def validate(value: Any) -> Any:
        if isinstance(value, str) and not regex.match(value):
            raise ValueError(f"{value!r} is not a valid {what} (expected {pattern})")
        return value

    return validate


def _non_blank(value: Any) -> Any:
    if isinstance(value, str):
        if value == "":
            raise ValueError("must not be blank")
        _no_padding(value)
    return value


E = TypeVar("E", bound=StrEnum)


def _to_enum(enum_cls: type[E]) -> Callable[[Any], Any]:
    allowed = ", ".join(m.value for m in enum_cls)

    def validate(value: Any) -> Any:
        if isinstance(value, str) and not isinstance(value, enum_cls):
            try:
                return enum_cls(value)  # exact, case-sensitive match on the value
            except ValueError:
                raise ValueError(f"{value!r} is not one of: {allowed}") from None
        return value

    return validate


# --------------------------------------------------------------------------------------
# Controlled vocabularies
# --------------------------------------------------------------------------------------


class CustomerStatus(StrEnum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"


class ProductType(StrEnum):
    LIFE = "LIFE"
    CRITICAL_ILLNESS = "CRITICAL_ILLNESS"
    DISABILITY = "DISABILITY"


class PolicyStatus(StrEnum):
    ACTIVE = "ACTIVE"
    LAPSED = "LAPSED"
    MATURED = "MATURED"
    CANCELLED = "CANCELLED"


class ClaimType(StrEnum):
    ACCIDENTAL = "ACCIDENTAL"
    CRITICAL_ILLNESS = "CRITICAL_ILLNESS"
    DEATH = "DEATH"
    DISABILITY = "DISABILITY"


class ClaimStatus(StrEnum):
    """Simplified lifecycle (ADR-0001): APPROVED = awaiting payment, PAID = disbursed."""

    SUBMITTED = "SUBMITTED"
    UNDER_REVIEW = "UNDER_REVIEW"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    PAID = "PAID"


class Relationship(StrEnum):
    SPOUSE = "Spouse"
    CHILD = "Child"
    PARENT = "Parent"
    SIBLING = "Sibling"
    OTHER = "Other"


class Currency(StrEnum):
    INR = "INR"


# --------------------------------------------------------------------------------------
# Annotated field types
# --------------------------------------------------------------------------------------

CUSTOMER_ID_PATTERN = r"^CUST\d{4}$"
PRODUCT_ID_PATTERN = r"^PR_[A-Z0-9_]+$"
POLICY_ID_PATTERN = r"^POL\d{5}$"
CLAIM_ID_PATTERN = r"^CLM\d{5}$"
BENEFICIARY_ID_PATTERN = r"^BEN\d{5}$"

# Identifiers stay str: they are labels, not quantities (leading zeros matter).
CustomerId = Annotated[str, BeforeValidator(_matches(CUSTOMER_ID_PATTERN, "customer ID"))]
ProductId = Annotated[str, BeforeValidator(_matches(PRODUCT_ID_PATTERN, "product ID"))]
PolicyId = Annotated[str, BeforeValidator(_matches(POLICY_ID_PATTERN, "policy ID"))]
ClaimId = Annotated[str, BeforeValidator(_matches(CLAIM_ID_PATTERN, "claim ID"))]
BeneficiaryId = Annotated[str, BeforeValidator(_matches(BENEFICIARY_ID_PATTERN, "beneficiary ID"))]

Text = Annotated[str, BeforeValidator(_non_blank)]
IsoDate = Annotated[date, BeforeValidator(_to_date)]
Money = Annotated[Decimal, BeforeValidator(_decimal_validator(max_places=2))]
Percentage = Annotated[
    Decimal, BeforeValidator(_decimal_validator(max_places=2, upper=Decimal(100)))
]
WholeAmount = Annotated[int, BeforeValidator(_to_whole_number)]
StrictBool = Annotated[bool, BeforeValidator(_to_bool)]


# Vocabulary fields: exact, case-sensitive value match ("APPROVED" ok, "approved" rejected).
CustomerStatusField = Annotated[CustomerStatus, BeforeValidator(_to_enum(CustomerStatus))]
ProductTypeField = Annotated[ProductType, BeforeValidator(_to_enum(ProductType))]
PolicyStatusField = Annotated[PolicyStatus, BeforeValidator(_to_enum(PolicyStatus))]
ClaimTypeField = Annotated[ClaimType, BeforeValidator(_to_enum(ClaimType))]
ClaimStatusField = Annotated[ClaimStatus, BeforeValidator(_to_enum(ClaimStatus))]
RelationshipField = Annotated[Relationship, BeforeValidator(_to_enum(Relationship))]
CurrencyField = Annotated[Currency, BeforeValidator(_to_enum(Currency))]
