"""Regression gate: the committed source dataset must satisfy every data rule.

If someone edits data/raw by hand or regenerates it incorrectly, these tests fail.
The negative fixture proves the same checks still *detect* each violation.
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import date
from pathlib import Path

import pytest

from insuregraph.profiling import (
    ERROR,
    build_summary,
    load_profile,
    load_tables,
    run_checks,
    snapshot_date,
)

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "data"
NEGATIVE = REPO / "tests" / "fixtures" / "negative" / "v1.0.0_rule_violations"


def error_counts(data_dir: Path) -> Counter[str]:
    headers, tables = load_tables(data_dir / "raw")
    as_of = snapshot_date(load_profile(data_dir))
    assert as_of is not None
    return Counter(f.check for f in run_checks(headers, tables, as_of) if f.severity == ERROR)


def test_profile_declares_snapshot_2026_12_31() -> None:
    assert snapshot_date(load_profile(DATA)) == date(2026, 12, 31)


def test_source_dataset_has_no_errors() -> None:
    assert error_counts(DATA) == Counter()


def test_source_row_counts_match_profile() -> None:
    summary = build_summary(DATA)
    assert all(c["matches"] for c in summary["row_counts"].values())
    assert summary["row_counts"]["customers"]["actual"] == 350


@pytest.mark.parametrize(
    "rule", ["claim_before_issue", "claim_payment_status", "minor_policyholder", "future_date"]
)
def test_source_dataset_satisfies_business_rule(rule: str) -> None:
    assert error_counts(DATA)[rule] == 0


def test_negative_fixture_violates_exactly_the_three_rules() -> None:
    assert error_counts(NEGATIVE) == Counter(
        {"claim_before_issue": 1, "claim_payment_status": 1, "minor_policyholder": 1}
    )


def test_missing_snapshot_and_as_of_is_an_actionable_error(tmp_path: Path) -> None:
    (tmp_path / "raw").symlink_to(DATA / "raw")
    (tmp_path / "DATASET_PROFILE.json").write_text(json.dumps({"counts": {}}))
    with pytest.raises(ValueError, match="snapshot_date"):
        build_summary(tmp_path)
