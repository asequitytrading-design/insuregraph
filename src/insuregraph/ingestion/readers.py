"""Contract-validating CSV readers: text rows in, typed immutable records out.

This is the system *boundary*. Everything downstream (RDF builder, Neo4j loader, RAG) receives
``Dataset`` objects whose fields are already ``date``, ``Decimal``, ``bool`` and enum values —
it never re-parses strings.

Behaviour:
- The header must contain exactly the model's fields, in any order (else ``DataContractError``).
- Every row is validated; *all* failures are collected and raised together, each with file,
  CSV line number, record ID, field and message. No row is skipped or repaired.
- Duplicate primary keys within a file are errors (identity matters for idempotent loading).
- Cross-table rules (foreign keys, dates across entities, ages, allocation totals) are NOT
  checked here; run ``insuregraph.profiling`` for those.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypeVar

from pydantic import ValidationError

from insuregraph.domain.models import (
    MODELS,
    Beneficiary,
    Claim,
    Customer,
    Policy,
    Product,
    Record,
)

R = TypeVar("R", bound=Record)

MAX_ERRORS_IN_MESSAGE = 20


@dataclass(frozen=True)
class RowError:
    """One contract violation, located precisely enough to fix by hand."""

    file: str
    line: int  # 1-based physical CSV line; the header is line 1
    record_id: str
    field: str
    message: str

    def __str__(self) -> str:
        return f"{self.file}:{self.line} [{self.record_id}] {self.field}: {self.message}"


class DataContractError(ValueError):
    """Raised when a source file violates the data contract. Carries every error found."""

    def __init__(self, errors: list[RowError]) -> None:
        self.errors = errors
        shown = "\n  ".join(str(e) for e in errors[:MAX_ERRORS_IN_MESSAGE])
        more = len(errors) - MAX_ERRORS_IN_MESSAGE
        suffix = f"\n  ... and {more} more" if more > 0 else ""
        super().__init__(f"{len(errors)} data contract violation(s):\n  {shown}{suffix}")


def read_records(path: Path, model: type[R]) -> tuple[R, ...]:
    """Read one CSV into validated, immutable records of ``model``.

    Raises:
        FileNotFoundError: the file does not exist.
        DataContractError: header mismatch, invalid rows, or duplicate primary keys.
    """
    if not path.is_file():
        raise FileNotFoundError(f"Source file not found: {path}")

    expected = list(model.model_fields)
    errors: list[RowError] = []
    records: list[R] = []
    first_line_of: dict[str, int] = {}

    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        header = list(reader.fieldnames or [])
        missing = [c for c in expected if c not in header]
        extra = [c for c in header if c not in expected]
        if missing or extra or len(header) != len(set(header)):
            detail = f"missing={missing} extra={extra} header={header}"
            raise DataContractError([RowError(path.name, 1, "-", "<header>", detail)])

        for row in reader:
            line = reader.line_num  # physical line of the row just read
            record_id = row.get(model.primary_key) or f"<line {line}>"
            if None in row or any(v is None for v in row.values()):
                errors.append(
                    RowError(path.name, line, record_id, "<row>", "wrong number of columns")
                )
                continue
            try:
                record = model.model_validate(row)
            except ValidationError as exc:
                for err in exc.errors(include_url=False):
                    loc = ".".join(str(p) for p in err["loc"]) or "<record>"
                    msg = err["msg"].removeprefix("Value error, ")
                    errors.append(RowError(path.name, line, record_id, loc, msg))
                continue
            if record.key in first_line_of:
                errors.append(
                    RowError(
                        path.name,
                        line,
                        record.key,
                        model.primary_key,
                        f"duplicate primary key (first seen on line {first_line_of[record.key]})",
                    )
                )
                continue
            first_line_of[record.key] = line
            records.append(record)

    if errors:
        raise DataContractError(errors)
    return tuple(records)


@dataclass(frozen=True)
class Dataset:
    """All five source entities, validated record-by-record. Tuples preserve file order."""

    customers: tuple[Customer, ...]
    products: tuple[Product, ...]
    policies: tuple[Policy, ...]
    claims: tuple[Claim, ...]
    beneficiaries: tuple[Beneficiary, ...]
    source_dir: Path = field(compare=False)

    def counts(self) -> dict[str, int]:
        return {name: len(getattr(self, name)) for name in MODELS}


def read_dataset(raw_dir: Path) -> Dataset:
    """Read and validate all five CSVs in ``raw_dir``.

    Errors from every file are collected first, so one run reports all problems.
    """
    loaded: dict[str, tuple[Record, ...]] = {}
    errors: list[RowError] = []
    for name, model in MODELS.items():
        try:
            loaded[name] = read_records(raw_dir / f"{name}.csv", model)
        except DataContractError as exc:
            errors.extend(exc.errors)
    if errors:
        raise DataContractError(errors)
    return Dataset(source_dir=raw_dir, **loaded)  # type: ignore[arg-type]
