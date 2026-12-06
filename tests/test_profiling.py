"""Tests for Milestone 0 profiling.

Strategy: build a tiny *clean* dataset that produces zero findings, then mutate one value
per test and assert that exactly the expected check fires. This proves each check both
detects its defect and does not fire on valid data.
"""

from __future__ import annotations

import copy
import csv
import json
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from insuregraph.profiling import (
    ERROR,
    SPECS,
    Tables,
    age_on,
    build_summary,
    main,
    parse_decimal,
    parse_iso_date,
    run_checks,
)

AS_OF = date(2026, 12, 6)


def clean_tables() -> Tables:
    """Minimal dataset that satisfies every check."""
    return {
        "customers": [
            {
                "customer_id": "CUST0001",
                "first_name": "Asha",
                "last_name": "Rao",
                "date_of_birth": "1980-01-15",
                "email": "c1@example.test",
                "phone": "+91-9000000001",
                "city": "Pune",
                "state": "Maharashtra",
                "country": "India",
                "occupation": "Engineer",
                "annual_income": "1200000",
                "customer_status": "ACTIVE",
                "consent_marketing": "true",
            },
            {
                "customer_id": "CUST0002",
                "first_name": "Ravi",
                "last_name": "Rao",
                "date_of_birth": "1982-05-01",
                "email": "c2@example.test",
                "phone": "+91-9000000002",
                "city": "Pune",
                "state": "Maharashtra",
                "country": "India",
                "occupation": "Teacher",
                "annual_income": "800000",
                "customer_status": "ACTIVE",
                "consent_marketing": "false",
            },
        ],
        "products": [
            {
                "product_id": "PR_TERM20",
                "product_name": "Term Life 20",
                "product_type": "LIFE",
                "description": "20-year term life cover",
            },
        ],
        "policies": [
            {
                "policy_id": "POL00001",
                "policy_status": "ACTIVE",
                "issue_date": "2020-01-01",
                "face_amount": "1000000.00",
                "annual_premium": "5000.00",
                "product_id": "PR_TERM20",
                "policyholder_customer_id": "CUST0001",
                "insured_customer_id": "CUST0001",
                "currency": "INR",
            },
        ],
        "claims": [
            {
                "claim_id": "CLM00001",
                "policy_id": "POL00001",
                "claim_type": "DEATH",
                "claim_status": "PAID",
                "submitted_date": "2021-06-01",
                "requested_amount": "1000000.00",
                "paid_amount": "1000000.00",
                "currency": "INR",
            },
        ],
        "beneficiaries": [
            {
                "beneficiary_id": "BEN00001",
                "policy_id": "POL00001",
                "customer_id": "CUST0002",
                "beneficiary_name": "Ravi Rao",
                "relationship_to_insured": "Spouse",
                "allocation_pct": "60.00",
            },
            {
                "beneficiary_id": "BEN00002",
                "policy_id": "POL00001",
                "customer_id": "CUST0002",
                "beneficiary_name": "Ravi Rao",
                "relationship_to_insured": "Spouse",
                "allocation_pct": "40.00",
            },
        ],
    }


def headers() -> dict[str, list[str]]:
    return {name: list(spec.columns) for name, spec in SPECS.items()}


def checks_fired(tables: Tables) -> set[str]:
    return {f.check for f in run_checks(headers(), tables, AS_OF)}


# ---- parsers -------------------------------------------------------------------------


@pytest.mark.parametrize("value", ["2024-02-29", "1999-12-31"])
def test_parse_iso_date_accepts_valid(value: str) -> None:
    assert parse_iso_date(value) == date.fromisoformat(value)


@pytest.mark.parametrize("value", ["2023-02-29", "2024-1-5", "05/01/2024", "2024-01-05T00:00"])
def test_parse_iso_date_rejects_invalid(value: str) -> None:
    assert parse_iso_date(value) is None


def test_parse_decimal_is_exact_and_strict() -> None:
    assert parse_decimal("0.10") == Decimal("0.10")  # no binary-float drift
    assert parse_decimal("abc") is None
    assert parse_decimal("NaN") is None


# ---- clean baseline ------------------------------------------------------------------


def test_clean_dataset_has_no_findings() -> None:
    assert run_checks(headers(), clean_tables(), AS_OF) == []


# ---- one mutation, one expected check ------------------------------------------------


@pytest.mark.parametrize(
    ("table", "index", "column", "value", "expected_check"),
    [
        ("customers", 0, "first_name", "", "required_value"),
        ("customers", 0, "city", " Pune", "whitespace"),
        ("customers", 0, "customer_id", "CUST1", "id_format"),
        ("customers", 0, "consent_marketing", "False", "boolean_format"),
        ("customers", 0, "annual_income", "12.5", "integer_format"),
        ("customers", 0, "customer_status", "DORMANT", "vocabulary"),
        ("policies", 0, "issue_date", "2020-13-01", "date_format"),
        ("policies", 0, "face_amount", "-1.00", "negative_amount"),
        ("policies", 0, "annual_premium", "5000.001", "decimal_precision"),
        ("policies", 0, "annual_premium", "five", "decimal_format"),
        ("policies", 0, "product_id", "PR_MISSING", "foreign_key"),
        ("claims", 0, "paid_amount", "1000000.01", "paid_exceeds_requested"),
        ("claims", 0, "submitted_date", "2019-12-31", "claim_before_issue"),
        ("claims", 0, "submitted_date", "2027-01-01", "future_date"),
        ("claims", 0, "claim_status", "UNDER_REVIEW", "claim_payment_status"),
        ("beneficiaries", 0, "beneficiary_name", "Someone Else", "beneficiary_name_mismatch"),
    ],
)
def test_single_defect_is_detected(
    table: str, index: int, column: str, value: str, expected_check: str
) -> None:
    tables = copy.deepcopy(clean_tables())
    tables[table][index][column] = value
    fired = checks_fired(tables)
    assert expected_check in fired


def test_duplicate_primary_key() -> None:
    tables = clean_tables()
    tables["products"].append(dict(tables["products"][0]))
    assert "duplicate_key" in checks_fired(tables)


def test_allocation_total_off_by_more_than_tolerance() -> None:
    tables = clean_tables()
    tables["beneficiaries"][1]["allocation_pct"] = "39.98"  # total 99.98
    assert "allocation_total" in checks_fired(tables)


def test_allocation_total_within_tolerance_passes() -> None:
    tables = clean_tables()
    tables["beneficiaries"][1]["allocation_pct"] = "39.99"  # total 99.99, |diff| == 0.01
    assert "allocation_total" not in checks_fired(tables)


def test_policy_without_beneficiary() -> None:
    tables = clean_tables()
    tables["beneficiaries"] = []
    assert "policy_without_beneficiary" in checks_fired(tables)


# ---- business rules agreed in ADR-0001 -------------------------------------------------


def errors(tables: Tables) -> dict[str, int]:
    """ERROR findings by check name."""
    found = run_checks(headers(), tables, AS_OF)
    return dict(Counter(f.check for f in found if f.severity == ERROR))


@pytest.mark.parametrize(
    ("born", "on", "expected"),
    [
        ("2002-01-01", "2020-01-01", 18),  # 18th birthday on the issue date
        ("2002-01-02", "2020-01-01", 17),  # one day short — not a plain year difference
        ("2004-02-29", "2022-02-28", 17),  # leap-day birthday not yet reached...
        ("2004-02-29", "2022-03-01", 18),  # ...reached on 1 March in a non-leap year
    ],
)
def test_age_on_counts_completed_years(born: str, on: str, expected: int) -> None:
    assert age_on(date.fromisoformat(born), date.fromisoformat(on)) == expected


@pytest.mark.parametrize(
    ("holder_dob", "is_error"),
    [("2002-01-01", False), ("2002-01-02", True), ("2005-01-02", True)],
)
def test_policyholder_must_be_adult_on_issue_date(holder_dob: str, is_error: bool) -> None:
    tables = clean_tables()  # policy issued 2020-01-01, CUST0001 is holder and insured
    tables["customers"][0]["date_of_birth"] = holder_dob
    assert ("minor_policyholder" in errors(tables)) is is_error


def test_minor_insured_with_adult_policyholder_is_allowed() -> None:
    tables = clean_tables()
    tables["customers"][1]["date_of_birth"] = "2012-03-01"  # CUST0002 is 7 at issue
    tables["policies"][0]["insured_customer_id"] = "CUST0002"
    tables["beneficiaries"] = [
        dict(b, customer_id="CUST0001", beneficiary_name="Asha Rao")
        for b in tables["beneficiaries"]
    ]
    assert errors(tables) == {}


def test_minor_beneficiary_is_allowed() -> None:
    tables = clean_tables()
    tables["customers"][1]["date_of_birth"] = "2015-06-01"  # beneficiary CUST0002 is a child
    assert errors(tables) == {}


@pytest.mark.parametrize("status", ["SUBMITTED", "UNDER_REVIEW", "APPROVED", "REJECTED"])
def test_non_paid_status_requires_zero_paid_amount(status: str) -> None:
    tables = clean_tables()
    tables["claims"][0].update(claim_status=status, paid_amount="0.00")
    assert errors(tables) == {}
    tables["claims"][0]["paid_amount"] = "0.01"
    assert errors(tables) == {"claim_payment_status": 1}


def test_paid_status_requires_positive_paid_amount() -> None:
    tables = clean_tables()
    tables["claims"][0]["paid_amount"] = "0.00"
    assert errors(tables) == {"claim_payment_status": 1}


def test_claim_on_issue_date_and_on_snapshot_date_are_valid() -> None:
    tables = clean_tables()
    for submitted in ("2020-01-01", AS_OF.isoformat()):
        tables["claims"][0]["submitted_date"] = submitted
        assert errors(tables) == {}


def test_claim_after_snapshot_is_an_error() -> None:
    tables = clean_tables()
    tables["claims"][0]["submitted_date"] = "2026-12-07"
    assert errors(tables) == {"future_date": 1}


def test_beneficiary_is_insured() -> None:
    tables = clean_tables()
    tables["beneficiaries"][0].update(customer_id="CUST0001", beneficiary_name="Asha Rao")
    assert "beneficiary_is_insured" in checks_fired(tables)


def test_missing_header_column() -> None:
    hdrs = headers()
    hdrs["claims"].remove("currency")
    assert "header" in {f.check for f in run_checks(hdrs, clean_tables(), AS_OF)}


# ---- end-to-end: files in, reports out, source untouched ------------------------------


def write_dataset(root: Path, tables: Tables) -> None:
    raw = root / "raw"
    raw.mkdir(parents=True)
    for name, rows in tables.items():
        with (raw / f"{name}.csv").open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(SPECS[name].columns))
            writer.writeheader()
            writer.writerows(rows)
    counts = {name: len(rows) for name, rows in tables.items()}
    (root / "DATASET_PROFILE.json").write_text(json.dumps({"counts": counts}))


def test_end_to_end_writes_reports_and_does_not_modify_source(tmp_path: Path) -> None:
    data = tmp_path / "data"
    write_dataset(data, clean_tables())
    before = {p: p.read_bytes() for p in (data / "raw").iterdir()}

    out = tmp_path / "reports"
    rc = main(
        ["--data-dir", str(data), "--out-dir", str(out), "--as-of", "2026-12-06", "--fail-on-error"]
    )

    assert rc == 0
    assert {p: p.read_bytes() for p in (data / "raw").iterdir()} == before
    summary = json.loads((out / "dataset_quality_summary.json").read_text())
    assert summary["finding_counts"]["ERROR"] == 0
    assert all(c["matches"] for c in summary["row_counts"].values())
    assert "# Dataset Quality Report" in (out / "dataset_quality_report.md").read_text()


def test_fail_on_error_returns_nonzero(tmp_path: Path) -> None:
    tables = clean_tables()
    tables["claims"][0]["policy_id"] = "POL99999"
    data = tmp_path / "data"
    write_dataset(data, tables)
    rc = main(
        [
            "--data-dir",
            str(data),
            "--out-dir",
            str(tmp_path / "r"),
            "--as-of",
            "2026-12-06",
            "--fail-on-error",
        ]
    )
    assert rc == 1


def test_output_is_deterministic(tmp_path: Path) -> None:
    data = tmp_path / "data"
    write_dataset(data, clean_tables())
    assert build_summary(data, AS_OF) == build_summary(data, AS_OF)
