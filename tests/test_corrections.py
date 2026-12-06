"""Tests for the deterministic v1.0.0 -> v1.1.0 correction pass."""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

import pytest

from insuregraph.dataset.corrections import (
    SNAPSHOT_DATE,
    CorrectionError,
    apply_corrections,
    main,
    write_tables,
)
from insuregraph.profiling import ERROR, SPECS, age_on, load_tables, run_checks

REPO = Path(__file__).resolve().parents[1]
ARCHIVE = REPO / "data" / "archive" / "v1.0.0"
RAW = REPO / "data" / "raw"
LOG = REPO / "data" / "CORRECTIONS_v1.1.0.csv"


@pytest.fixture(scope="module")
def v100():
    headers, tables = load_tables(ARCHIVE)
    return headers, tables


def test_corrected_v100_has_no_errors(v100) -> None:
    headers, tables = v100
    corrected, _ = apply_corrections(tables)
    assert [f for f in run_checks(headers, corrected, SNAPSHOT_DATE) if f.severity == ERROR] == []


def test_correction_counts_per_rule(v100) -> None:
    _, tables = v100
    _, log = apply_corrections(tables)
    by_rule: dict[str, int] = {}
    for c in log:
        by_rule[c.rule] = by_rule.get(c.rule, 0) + 1
    assert by_rule == {"claim_date_window": 76, "claim_payment_status": 26, "policyholder_adult": 8}


def test_input_is_not_mutated(v100) -> None:
    _, tables = v100
    before = repr(tables)
    apply_corrections(tables)
    assert repr(tables) == before


def test_is_deterministic(v100) -> None:
    _, tables = v100
    assert apply_corrections(tables) == apply_corrections(tables)


def test_is_independent_of_row_order(v100) -> None:
    _, tables = v100
    shuffled = {name: list(reversed(rows)) for name, rows in tables.items()}
    _, log_a = apply_corrections(tables)
    _, log_b = apply_corrections(shuffled)
    assert len(log_a) == len(log_b) and set(log_a) == set(log_b)


def test_only_logged_fields_change(v100) -> None:
    """Every difference between input and output is in the log, and vice versa."""
    _, tables = v100
    corrected, log = apply_corrections(tables)
    logged = {(c.table, c.record_id, c.field) for c in log}
    observed = set()
    for name, rows in tables.items():
        key = SPECS[name].primary_key
        for old, new in zip(rows, corrected[name], strict=True):
            for col in old:
                if old[col] != new[col]:
                    observed.add((name, old[key], col))
    assert observed == logged


def test_correction_is_idempotent(v100) -> None:
    _, tables = v100
    once, _ = apply_corrections(tables)
    twice, second_log = apply_corrections(once)
    assert second_log == [] and twice == once


def test_reassigned_policyholders_are_adults_and_insured_kept(v100) -> None:
    _, tables = v100
    corrected, log = apply_corrections(tables)
    dob = {c["customer_id"]: date.fromisoformat(c["date_of_birth"]) for c in tables["customers"]}
    original = {p["policy_id"]: p for p in tables["policies"]}
    for p in corrected["policies"]:
        if any(c.record_id == p["policy_id"] for c in log):
            issue = date.fromisoformat(p["issue_date"])
            assert age_on(dob[p["policyholder_customer_id"]], issue) >= 18
            assert p["insured_customer_id"] == original[p["policy_id"]]["insured_customer_id"]
            assert p["policyholder_customer_id"] != p["insured_customer_id"]


def test_paid_claim_with_zero_amount_is_refused() -> None:
    tables = {
        "customers": [],
        "products": [],
        "policies": [],
        "beneficiaries": [],
        "claims": [
            {
                "claim_id": "CLM00001",
                "policy_id": "POL00001",
                "claim_status": "PAID",
                "submitted_date": "2021-01-01",
                "paid_amount": "0.00",
            }
        ],
    }
    tables["policies"] = [
        {
            "policy_id": "POL00001",
            "issue_date": "2020-01-01",
            "policyholder_customer_id": "CUST0001",
            "insured_customer_id": "CUST0001",
        }
    ]
    tables["customers"] = [{"customer_id": "CUST0001", "date_of_birth": "1980-01-01"}]
    with pytest.raises(CorrectionError, match="will not be invented"):
        apply_corrections(tables)


def test_policy_issued_after_snapshot_is_refused() -> None:
    tables = {
        "customers": [{"customer_id": "CUST0001", "date_of_birth": "1980-01-01"}],
        "products": [],
        "beneficiaries": [],
        "policies": [
            {
                "policy_id": "POL00001",
                "issue_date": "2027-01-01",
                "policyholder_customer_id": "CUST0001",
                "insured_customer_id": "CUST0001",
            }
        ],
        "claims": [
            {
                "claim_id": "CLM00001",
                "policy_id": "POL00001",
                "claim_status": "SUBMITTED",
                "submitted_date": "2026-01-01",
                "paid_amount": "0.00",
            }
        ],
    }
    with pytest.raises(CorrectionError, match="after snapshot"):
        apply_corrections(tables)


def test_unchanged_tables_round_trip_byte_identical(v100, tmp_path: Path) -> None:
    _, tables = v100
    write_tables(tmp_path, tables)
    for src in ARCHIVE.glob("*.csv"):
        assert (tmp_path / src.name).read_bytes() == src.read_bytes(), src.name


def test_committed_data_matches_regeneration(tmp_path: Path) -> None:
    """data/raw and the correction log are exactly what the script produces from the archive."""
    out, log = tmp_path / "raw", tmp_path / "log.csv"
    assert main(["--input", str(ARCHIVE), "--output", str(out), "--log", str(log)]) == 0
    for produced in out.glob("*.csv"):
        assert produced.read_bytes() == (RAW / produced.name).read_bytes(), produced.name
    assert log.read_bytes() == LOG.read_bytes()


def test_correction_log_is_well_formed() -> None:
    with LOG.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 110
    assert all(r["old_value"] != r["new_value"] for r in rows)


def test_refuses_to_overwrite_archive() -> None:
    with pytest.raises(SystemExit):
        main(["--input", str(ARCHIVE), "--output", str(ARCHIVE)])
