"""Source-data quality gate: the single check that must pass before data is loaded anywhere.

Combines the two validation layers:
1. **Contract** (``readers.read_dataset``): headers, types, vocabularies, record-level rules,
   duplicate keys — per file.
2. **Dataset rules** (``profiling.run_checks``): foreign keys, claim vs policy dates, snapshot
   date, policyholder age, allocation totals — across files.

The CLI ``validate`` command and, later, the RDF builder and Neo4j loader call this function, so
the rules live in one place and orchestration code contains none.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from insuregraph.ingestion.readers import DataContractError, Dataset, RowError, read_dataset
from insuregraph.profiling import (
    ERROR,
    Finding,
    load_profile,
    load_tables,
    run_checks,
    snapshot_date,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class GateResult:
    data_dir: Path
    as_of: date
    dataset: Dataset | None  # None when the contract layer failed
    contract_errors: tuple[RowError, ...]
    findings: tuple[Finding, ...]

    @property
    def errors(self) -> tuple[Finding, ...]:
        return tuple(f for f in self.findings if f.severity == ERROR)

    @property
    def warnings(self) -> tuple[Finding, ...]:
        return tuple(f for f in self.findings if f.severity != ERROR)

    @property
    def passed(self) -> bool:
        return not self.contract_errors and not self.errors


def run_quality_gate(data_dir: Path, as_of: date | None = None) -> GateResult:
    """Validate ``data_dir/raw`` against the contract and the dataset rules.

    ``as_of`` defaults to ``snapshot_date`` in ``data_dir/DATASET_PROFILE.json``.
    Raises ``FileNotFoundError`` / ``ValueError`` for an unusable data directory.
    """
    raw = data_dir / "raw"
    resolved_as_of = as_of or snapshot_date(load_profile(data_dir))
    if resolved_as_of is None:
        raise ValueError(
            "No reference date: pass --as-of or set snapshot_date in "
            f"{data_dir / 'DATASET_PROFILE.json'}"
        )

    dataset: Dataset | None = None
    contract_errors: tuple[RowError, ...] = ()
    try:
        dataset = read_dataset(raw)
        logger.info("Contract checks passed: %s", dataset.counts())
    except DataContractError as exc:
        contract_errors = tuple(exc.errors)
        logger.info("Contract checks failed: %d violation(s)", len(contract_errors))

    headers, tables = load_tables(raw)
    findings = tuple(run_checks(headers, tables, resolved_as_of))
    logger.info(
        "Dataset rules checked as of %s: %d finding(s)", resolved_as_of.isoformat(), len(findings)
    )
    return GateResult(
        data_dir=data_dir,
        as_of=resolved_as_of,
        dataset=dataset,
        contract_errors=contract_errors,
        findings=findings,
    )
