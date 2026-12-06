"""Tests for contract-validating CSV readers."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from insuregraph.domain.models import Product
from insuregraph.ingestion.readers import DataContractError, read_dataset, read_records

REPO = Path(__file__).resolve().parents[1]
RAW = REPO / "data" / "raw"
HEADER = "product_id,product_name,product_type,description\r\n"


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "products.csv"
    path.write_text(text, encoding="utf-8", newline="")
    return path


def test_reads_real_dataset_with_profile_counts() -> None:
    ds = read_dataset(RAW)
    assert ds.counts() == {
        "customers": 350, "products": 6, "policies": 430, "claims": 189, "beneficiaries": 558,
    }  # fmt: skip


def test_reading_is_deterministic_and_preserves_file_order() -> None:
    a, b = read_dataset(RAW), read_dataset(RAW)
    assert a == b
    assert [p.policy_id for p in a.policies[:3]] == ["POL00001", "POL00002", "POL00003"]


def test_reading_does_not_modify_source(tmp_path: Path) -> None:
    copy = tmp_path / "raw"
    shutil.copytree(RAW, copy)
    before = {p.name: p.read_bytes() for p in copy.iterdir()}
    read_dataset(copy)
    assert {p.name: p.read_bytes() for p in copy.iterdir()} == before


def test_all_errors_are_collected_with_line_and_record(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        HEADER
        + "PR_A,A,LIFE,ok\r\n"
        + "PR_B,B,PET,bad type\r\n"  # line 3
        + "bad_id,C,LIFE,bad id\r\n",  # line 4
    )
    with pytest.raises(DataContractError) as exc:
        read_records(path, Product)
    errors = [(e.line, e.record_id, e.field) for e in exc.value.errors]
    assert errors == [(3, "PR_B", "product_type"), (4, "bad_id", "product_id")]
    assert "products.csv:3 [PR_B] product_type" in str(exc.value)


def test_duplicate_primary_key_reports_first_occurrence(tmp_path: Path) -> None:
    path = write(tmp_path, HEADER + "PR_A,A,LIFE,x\r\nPR_A,A2,LIFE,y\r\n")
    with pytest.raises(DataContractError, match="first seen on line 2"):
        read_records(path, Product)


@pytest.mark.parametrize(
    "header",
    [
        "product_id,product_name,product_type\r\n",  # missing column
        "product_id,product_name,product_type,description,extra\r\n",  # extra column
        "product_id,product_name,product_type,description,description\r\n",  # duplicate
    ],
)
def test_header_mismatch_is_rejected(tmp_path: Path, header: str) -> None:
    with pytest.raises(DataContractError, match="<header>"):
        read_records(write(tmp_path, header), Product)


def test_header_column_order_does_not_matter(tmp_path: Path) -> None:
    path = write(tmp_path, "description,product_type,product_name,product_id\r\nx,LIFE,A,PR_A\r\n")
    assert read_records(path, Product)[0].product_id == "PR_A"


@pytest.mark.parametrize("row", ["PR_A,A,LIFE\r\n", "PR_A,A,LIFE,x,surplus\r\n"])
def test_ragged_row_is_rejected(tmp_path: Path, row: str) -> None:
    with pytest.raises(DataContractError, match="wrong number of columns"):
        read_records(write(tmp_path, HEADER + row), Product)


def test_missing_file_is_actionable(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="products.csv"):
        read_records(tmp_path / "products.csv", Product)


def test_dataset_errors_from_all_files_are_reported_together() -> None:
    archive = REPO / "data" / "archive" / "v1.0.0"
    with pytest.raises(DataContractError) as exc:
        read_dataset(archive)
    # Only the record-level rule fires here; cross-table rules belong to profiling.
    assert {e.file for e in exc.value.errors} == {"claims.csv"}
    assert len(exc.value.errors) == 26
