"""Milestone 0 — dataset reconnaissance and data-quality profiling.

Reads the raw synthetic CSVs as *text* (no type inference), checks them against the
documented data contract, and writes a Markdown report plus a machine-readable JSON summary.

Design rules:
- Never modify source data. This module only reads and reports.
- Never coerce silently: a value that fails to parse becomes a Finding, not a default.
- Deterministic output: the "as of" date is an explicit input, and all collections are sorted.

Run:  python -m insuregraph.profiling --data-dir data --out-dir reports --as-of 2026-12-06
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

ERROR = "ERROR"  # violates the declared data contract — must be resolved before loading
WARNING = "WARNING"  # plausible-but-suspicious; needs a human decision, not an automatic fix

ALLOCATION_TOLERANCE = Decimal("0.01")  # allowed |sum - 100| per policy, in percentage points
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ADULT_AGE = 18


# --------------------------------------------------------------------------------------
# Data contract
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class TableSpec:
    """Declared contract for one CSV file. Values are always read as strings."""

    name: str
    primary_key: str
    columns: tuple[str, ...]
    id_patterns: dict[str, str] = field(default_factory=dict)
    date_columns: tuple[str, ...] = ()
    money_columns: tuple[str, ...] = ()  # non-negative decimals, at most 2 decimal places
    integer_columns: tuple[str, ...] = ()  # non-negative whole numbers
    boolean_columns: tuple[str, ...] = ()  # exactly "true" / "false"
    vocab: dict[str, frozenset[str]] = field(default_factory=dict)


CUSTOMER_ID = r"^CUST\d{4}$"
POLICY_ID = r"^POL\d{5}$"
PRODUCT_ID = r"^PR_[A-Z0-9_]+$"

SPECS: dict[str, TableSpec] = {
    "customers": TableSpec(
        name="customers",
        primary_key="customer_id",
        columns=(
            "customer_id",
            "first_name",
            "last_name",
            "date_of_birth",
            "email",
            "phone",
            "city",
            "state",
            "country",
            "occupation",
            "annual_income",
            "customer_status",
            "consent_marketing",
        ),
        id_patterns={"customer_id": CUSTOMER_ID},
        date_columns=("date_of_birth",),
        integer_columns=("annual_income",),
        boolean_columns=("consent_marketing",),
        vocab={"customer_status": frozenset({"ACTIVE", "INACTIVE"})},
    ),
    "products": TableSpec(
        name="products",
        primary_key="product_id",
        columns=("product_id", "product_name", "product_type", "description"),
        id_patterns={"product_id": PRODUCT_ID},
        # Not declared in docs/DATA_MODEL.md; aligned with the ontology's product subclasses.
        vocab={"product_type": frozenset({"LIFE", "CRITICAL_ILLNESS", "DISABILITY"})},
    ),
    "policies": TableSpec(
        name="policies",
        primary_key="policy_id",
        columns=(
            "policy_id",
            "policy_status",
            "issue_date",
            "face_amount",
            "annual_premium",
            "product_id",
            "policyholder_customer_id",
            "insured_customer_id",
            "currency",
        ),
        id_patterns={
            "policy_id": POLICY_ID,
            "product_id": PRODUCT_ID,
            "policyholder_customer_id": CUSTOMER_ID,
            "insured_customer_id": CUSTOMER_ID,
        },
        date_columns=("issue_date",),
        money_columns=("face_amount", "annual_premium"),
        vocab={
            "policy_status": frozenset({"ACTIVE", "LAPSED", "MATURED", "CANCELLED"}),
            "currency": frozenset({"INR"}),
        },
    ),
    "claims": TableSpec(
        name="claims",
        primary_key="claim_id",
        columns=(
            "claim_id",
            "policy_id",
            "claim_type",
            "claim_status",
            "submitted_date",
            "requested_amount",
            "paid_amount",
            "currency",
        ),
        id_patterns={"claim_id": r"^CLM\d{5}$", "policy_id": POLICY_ID},
        date_columns=("submitted_date",),
        money_columns=("requested_amount", "paid_amount"),
        vocab={
            # claim_type is "controlled vocabulary in source data" but not enumerated in the
            # docs; this set is the observed vocabulary and should be confirmed by the learner.
            "claim_type": frozenset({"ACCIDENTAL", "CRITICAL_ILLNESS", "DEATH", "DISABILITY"}),
            "claim_status": frozenset(
                {"SUBMITTED", "UNDER_REVIEW", "APPROVED", "REJECTED", "PAID"}
            ),
            "currency": frozenset({"INR"}),
        },
    ),
    "beneficiaries": TableSpec(
        name="beneficiaries",
        primary_key="beneficiary_id",
        columns=(
            "beneficiary_id",
            "policy_id",
            "customer_id",
            "beneficiary_name",
            "relationship_to_insured",
            "allocation_pct",
        ),
        id_patterns={
            "beneficiary_id": r"^BEN\d{5}$",
            "policy_id": POLICY_ID,
            "customer_id": CUSTOMER_ID,
        },
        money_columns=("allocation_pct",),  # same rule: non-negative, <= 2 dp
        vocab={
            # Observed vocabulary; not enumerated in the docs.
            "relationship_to_insured": frozenset({"Spouse", "Child", "Parent", "Sibling", "Other"}),
        },
    ),
}

# (child table, child column) -> (parent table, parent key)
FOREIGN_KEYS: tuple[tuple[str, str, str, str], ...] = (
    ("policies", "product_id", "products", "product_id"),
    ("policies", "policyholder_customer_id", "customers", "customer_id"),
    ("policies", "insured_customer_id", "customers", "customer_id"),
    ("claims", "policy_id", "policies", "policy_id"),
    ("beneficiaries", "policy_id", "policies", "policy_id"),
    ("beneficiaries", "customer_id", "customers", "customer_id"),
)


@dataclass(frozen=True)
class Finding:
    """One data-quality observation tied to a specific record and column."""

    check: str
    severity: str
    table: str
    record_id: str
    column: str
    message: str


Row = dict[str, str]
Tables = dict[str, list[Row]]


# --------------------------------------------------------------------------------------
# Strict parsers — return None instead of guessing
# --------------------------------------------------------------------------------------


def parse_iso_date(value: str) -> date | None:
    """Parse strictly as YYYY-MM-DD. Rejects '2024-1-5', '05/01/2024', timestamps, etc."""
    if not ISO_DATE_RE.match(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:  # e.g. 2024-02-30
        return None


def parse_decimal(value: str) -> Decimal | None:
    """Parse a finite decimal using Decimal (never float). Returns None if invalid."""
    try:
        d = Decimal(value)
    except InvalidOperation:
        return None
    return d if d.is_finite() else None


def decimal_places(d: Decimal) -> int:
    exponent = d.as_tuple().exponent
    return -exponent if isinstance(exponent, int) and exponent < 0 else 0


# --------------------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------------------


def load_table(path: Path) -> tuple[list[str], list[Row]]:
    """Read a CSV as strings. Returns (header, rows). No type conversion happens here."""
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)
        return list(reader.fieldnames or []), rows


def load_tables(raw_dir: Path) -> tuple[dict[str, list[str]], Tables]:
    headers: dict[str, list[str]] = {}
    tables: Tables = {}
    for name in SPECS:
        path = raw_dir / f"{name}.csv"
        if not path.exists():
            raise FileNotFoundError(f"Expected source file not found: {path}")
        headers[name], tables[name] = load_table(path)
    return headers, tables


# --------------------------------------------------------------------------------------
# Single-table checks
# --------------------------------------------------------------------------------------


def _rid(spec: TableSpec, row: Row, index: int) -> str:
    """Record identifier for findings; falls back to the 1-based data row number."""
    return row.get(spec.primary_key) or f"<row {index + 1}>"


def check_header(spec: TableSpec, header: list[str]) -> list[Finding]:
    findings = []
    missing = [c for c in spec.columns if c not in header]
    extra = [c for c in header if c not in spec.columns]
    if missing:
        findings.append(
            Finding("header", ERROR, spec.name, "-", ",".join(missing), "Missing expected columns")
        )
    if extra:
        findings.append(
            Finding("header", WARNING, spec.name, "-", ",".join(extra), "Unexpected extra columns")
        )
    return findings


def check_blanks_and_whitespace(spec: TableSpec, rows: list[Row]) -> list[Finding]:
    """All contract columns are required. Leading/trailing whitespace is flagged, not trimmed."""
    findings = []
    for i, row in enumerate(rows):
        for col in spec.columns:
            value = row.get(col)
            if value is None or value == "":
                findings.append(
                    Finding(
                        "required_value",
                        ERROR,
                        spec.name,
                        _rid(spec, row, i),
                        col,
                        "Blank or missing value",
                    )
                )
            elif value != value.strip():
                findings.append(
                    Finding(
                        "whitespace",
                        WARNING,
                        spec.name,
                        _rid(spec, row, i),
                        col,
                        f"Leading/trailing whitespace in {value!r}",
                    )
                )
    return findings


def check_primary_key(spec: TableSpec, rows: list[Row]) -> list[Finding]:
    counts = Counter(row.get(spec.primary_key, "") for row in rows)
    return [
        Finding(
            "duplicate_key",
            ERROR,
            spec.name,
            key,
            spec.primary_key,
            f"Primary key appears {n} times",
        )
        for key, n in sorted(counts.items())
        if key and n > 1
    ]


def check_id_patterns(spec: TableSpec, rows: list[Row]) -> list[Finding]:
    findings = []
    for col, pattern in spec.id_patterns.items():
        regex = re.compile(pattern)
        for i, row in enumerate(rows):
            value = row.get(col, "")
            if value and not regex.match(value):
                findings.append(
                    Finding(
                        "id_format",
                        ERROR,
                        spec.name,
                        _rid(spec, row, i),
                        col,
                        f"{value!r} does not match {pattern}",
                    )
                )
    return findings


def check_types(spec: TableSpec, rows: list[Row]) -> list[Finding]:
    findings = []
    for i, row in enumerate(rows):
        rid = _rid(spec, row, i)
        for col in spec.date_columns:
            value = row.get(col, "")
            if value and parse_iso_date(value) is None:
                findings.append(
                    Finding(
                        "date_format",
                        ERROR,
                        spec.name,
                        rid,
                        col,
                        f"{value!r} is not a valid ISO-8601 YYYY-MM-DD date",
                    )
                )
        for col in spec.money_columns:
            value = row.get(col, "")
            if not value:
                continue
            d = parse_decimal(value)
            if d is None:
                findings.append(
                    Finding(
                        "decimal_format", ERROR, spec.name, rid, col, f"{value!r} is not a decimal"
                    )
                )
            elif d < 0:
                findings.append(
                    Finding("negative_amount", ERROR, spec.name, rid, col, f"{value} is negative")
                )
            elif decimal_places(d) > 2:
                findings.append(
                    Finding(
                        "decimal_precision",
                        ERROR,
                        spec.name,
                        rid,
                        col,
                        f"{value} has more than 2 decimal places",
                    )
                )
        for col in spec.integer_columns:
            value = row.get(col, "")
            if value and not value.isdigit():
                findings.append(
                    Finding(
                        "integer_format",
                        ERROR,
                        spec.name,
                        rid,
                        col,
                        f"{value!r} is not a non-negative whole number",
                    )
                )
        for col in spec.boolean_columns:
            value = row.get(col, "")
            if value and value not in ("true", "false"):
                findings.append(
                    Finding(
                        "boolean_format",
                        ERROR,
                        spec.name,
                        rid,
                        col,
                        f"{value!r} is not exactly 'true' or 'false'",
                    )
                )
    return findings


def check_vocab(spec: TableSpec, rows: list[Row]) -> list[Finding]:
    findings = []
    for col, allowed in spec.vocab.items():
        for i, row in enumerate(rows):
            value = row.get(col, "")
            if value and value not in allowed:
                findings.append(
                    Finding(
                        "vocabulary",
                        ERROR,
                        spec.name,
                        _rid(spec, row, i),
                        col,
                        f"{value!r} not in {sorted(allowed)}",
                    )
                )
    return findings


# --------------------------------------------------------------------------------------
# Cross-table checks
# --------------------------------------------------------------------------------------


def check_foreign_keys(tables: Tables) -> list[Finding]:
    findings = []
    for child, col, parent, parent_key in FOREIGN_KEYS:
        parent_ids = {r[parent_key] for r in tables[parent]}
        spec = SPECS[child]
        for i, row in enumerate(tables[child]):
            value = row.get(col, "")
            if value and value not in parent_ids:
                findings.append(
                    Finding(
                        "foreign_key",
                        ERROR,
                        child,
                        _rid(spec, row, i),
                        col,
                        f"{value!r} not found in {parent}.{parent_key}",
                    )
                )
    return findings


def check_claim_amounts(tables: Tables) -> list[Finding]:
    """Claim payment rules (simplified lifecycle, see ADR-0001).

    - paid_amount must never exceed requested_amount.
    - PAID means payment disbursed: paid_amount > 0.
    - Every other status (SUBMITTED, UNDER_REVIEW, APPROVED, REJECTED): paid_amount == 0.
      APPROVED means "approved, awaiting payment".
    """
    findings = []
    for row in tables["claims"]:
        requested = parse_decimal(row.get("requested_amount", ""))
        paid = parse_decimal(row.get("paid_amount", ""))
        if requested is None or paid is None:
            continue  # already reported by check_types
        cid, status = row["claim_id"], row.get("claim_status", "")
        if paid > requested:
            findings.append(
                Finding(
                    "paid_exceeds_requested",
                    ERROR,
                    "claims",
                    cid,
                    "paid_amount",
                    f"paid {paid} > requested {requested}",
                )
            )
        if status == "PAID" and paid == 0:
            findings.append(
                Finding(
                    "claim_payment_status",
                    ERROR,
                    "claims",
                    cid,
                    "paid_amount",
                    "Status PAID but paid_amount is 0",
                )
            )
        if status != "PAID" and paid != 0:
            findings.append(
                Finding(
                    "claim_payment_status",
                    ERROR,
                    "claims",
                    cid,
                    "paid_amount",
                    f"Status {status} but paid_amount is {paid}",
                )
            )
    return findings


def check_beneficiary_allocations(tables: Tables) -> list[Finding]:
    """Per policy: allocations sum to 100 within tolerance; each allocation in (0, 100]."""
    findings = []
    totals: dict[str, Decimal] = defaultdict(Decimal)
    for row in tables["beneficiaries"]:
        pct = parse_decimal(row.get("allocation_pct", ""))
        if pct is None:
            continue
        if not (Decimal(0) < pct <= Decimal(100)):
            findings.append(
                Finding(
                    "allocation_range",
                    ERROR,
                    "beneficiaries",
                    row["beneficiary_id"],
                    "allocation_pct",
                    f"{pct} is outside (0, 100]",
                )
            )
        totals[row["policy_id"]] += pct
    for policy_id, total in sorted(totals.items()):
        if abs(total - Decimal(100)) > ALLOCATION_TOLERANCE:
            findings.append(
                Finding(
                    "allocation_total",
                    ERROR,
                    "beneficiaries",
                    policy_id,
                    "allocation_pct",
                    f"Allocations sum to {total}, not 100",
                )
            )
    designated = set(totals)
    for row in tables["policies"]:
        if row["policy_id"] not in designated:
            findings.append(
                Finding(
                    "policy_without_beneficiary",
                    WARNING,
                    "policies",
                    row["policy_id"],
                    "policy_id",
                    "Policy has no beneficiary designation",
                )
            )
    return findings


def age_on(born: date, on: date) -> int:
    """Completed years of age on a date (not a plain year difference).

    The birthday must have been reached: someone born 2008-06-15 is 17 on 2026-06-14 and
    18 on 2026-06-15. A 29 February birthday is reached on 1 March in non-leap years.
    """
    return on.year - born.year - ((on.month, on.day) < (born.month, born.day))


def check_temporal_rules(tables: Tables, as_of: date) -> list[Finding]:
    """Dates after the snapshot, claims before policy issue, and minor policyholders.

    Only the *policyholder* must be an adult at issue. The insured and beneficiaries may be
    minors (e.g. a parent-arranged policy on a child) — see ADR-0001.
    """
    findings = []
    dob = {
        r["customer_id"]: parse_iso_date(r.get("date_of_birth", "")) for r in tables["customers"]
    }
    issued = {r["policy_id"]: parse_iso_date(r.get("issue_date", "")) for r in tables["policies"]}

    for row in tables["customers"]:
        born = dob[row["customer_id"]]
        if born and born > as_of:
            findings.append(
                Finding(
                    "future_date",
                    ERROR,
                    "customers",
                    row["customer_id"],
                    "date_of_birth",
                    f"{born} is after snapshot date {as_of}",
                )
            )
    for row in tables["policies"]:
        pid, issue = row["policy_id"], issued[row["policy_id"]]
        if issue is None:
            continue
        if issue > as_of:
            findings.append(
                Finding(
                    "future_date",
                    ERROR,
                    "policies",
                    pid,
                    "issue_date",
                    f"{issue} is after snapshot date {as_of}",
                )
            )
        holder_dob = dob.get(row.get("policyholder_customer_id", ""))
        if holder_dob and age_on(holder_dob, issue) < ADULT_AGE:
            findings.append(
                Finding(
                    "minor_policyholder",
                    ERROR,
                    "policies",
                    pid,
                    "policyholder_customer_id",
                    f"Policyholder aged {age_on(holder_dob, issue)} at issue",
                )
            )
    for row in tables["claims"]:
        submitted = parse_iso_date(row.get("submitted_date", ""))
        if submitted is None:
            continue
        if submitted > as_of:
            findings.append(
                Finding(
                    "future_date",
                    ERROR,
                    "claims",
                    row["claim_id"],
                    "submitted_date",
                    f"{submitted} is after snapshot date {as_of}",
                )
            )
        issue = issued.get(row.get("policy_id", ""))
        if issue and submitted < issue:
            findings.append(
                Finding(
                    "claim_before_issue",
                    ERROR,
                    "claims",
                    row["claim_id"],
                    "submitted_date",
                    f"Submitted {submitted} before policy issue {issue}",
                )
            )
    return findings


def check_beneficiary_consistency(tables: Tables) -> list[Finding]:
    """Denormalised name matches the referenced customer; beneficiary is not the insured."""
    findings = []
    names = {r["customer_id"]: f"{r['first_name']} {r['last_name']}" for r in tables["customers"]}
    insured = {r["policy_id"]: r.get("insured_customer_id") for r in tables["policies"]}
    for row in tables["beneficiaries"]:
        bid, cust = row["beneficiary_id"], row.get("customer_id", "")
        expected = names.get(cust)
        if expected is not None and row.get("beneficiary_name") != expected:
            findings.append(
                Finding(
                    "beneficiary_name_mismatch",
                    WARNING,
                    "beneficiaries",
                    bid,
                    "beneficiary_name",
                    f"{row.get('beneficiary_name')!r} != customer name {expected!r}",
                )
            )
        if cust and insured.get(row.get("policy_id", "")) == cust:
            findings.append(
                Finding(
                    "beneficiary_is_insured",
                    WARNING,
                    "beneficiaries",
                    bid,
                    "customer_id",
                    "Beneficiary is the insured person on the policy",
                )
            )
    return findings


# --------------------------------------------------------------------------------------
# Descriptive statistics (facts, not findings)
# --------------------------------------------------------------------------------------


def _range(values: Iterable[object]) -> dict[str, str] | None:
    vals = sorted(v for v in values if v is not None)  # type: ignore[type-var]
    return {"min": str(vals[0]), "max": str(vals[-1])} if vals else None


def describe(tables: Tables) -> dict[str, object]:
    policies, claims, bens, customers = (
        tables["policies"],
        tables["claims"],
        tables["beneficiaries"],
        tables["customers"],
    )
    holders = Counter(p["policyholder_customer_id"] for p in policies)
    role_customers = (
        set(holders)
        | {p["insured_customer_id"] for p in policies}
        | {b["customer_id"] for b in bens}
    )
    claimed = {c["policy_id"] for c in claims}
    bens_per_policy = Counter(b["policy_id"] for b in bens)

    per_table: dict[str, object] = {}
    for name, spec in SPECS.items():
        rows = tables[name]
        per_table[name] = {
            "rows": len(rows),
            "blank_counts": {c: sum(1 for r in rows if not r.get(c)) for c in spec.columns},
            "distinct_counts": {c: len({r.get(c) for r in rows}) for c in spec.columns},
            "vocab_distribution": {
                c: dict(sorted(Counter(r.get(c, "") for r in rows).items())) for c in spec.vocab
            },
            "date_ranges": {
                c: _range(parse_iso_date(r.get(c, "")) for r in rows) for c in spec.date_columns
            },
            "amount_ranges": {
                c: _range(parse_decimal(r.get(c, "")) for r in rows)
                for c in (*spec.money_columns, *spec.integer_columns)
            },
        }

    return {
        "tables": per_table,
        "relationships": {
            "policies_with_different_holder_and_insured": sum(
                1 for p in policies if p["policyholder_customer_id"] != p["insured_customer_id"]
            ),
            "customers_holding_more_than_one_policy": sum(1 for n in holders.values() if n > 1),
            "customers_with_no_policy_role": len(
                {c["customer_id"] for c in customers} - role_customers
            ),
            "policies_with_no_claims": len({p["policy_id"] for p in policies} - claimed),
            "beneficiaries_per_policy_distribution": dict(
                sorted(Counter(bens_per_policy.values()).items())
            ),
        },
    }


# --------------------------------------------------------------------------------------
# Orchestration and reporting
# --------------------------------------------------------------------------------------


def run_checks(headers: dict[str, list[str]], tables: Tables, as_of: date) -> list[Finding]:
    findings: list[Finding] = []
    for name, spec in SPECS.items():
        rows = tables[name]
        findings += check_header(spec, headers[name])
        findings += check_blanks_and_whitespace(spec, rows)
        findings += check_primary_key(spec, rows)
        findings += check_id_patterns(spec, rows)
        findings += check_types(spec, rows)
        findings += check_vocab(spec, rows)
    findings += check_foreign_keys(tables)
    findings += check_claim_amounts(tables)
    findings += check_beneficiary_allocations(tables)
    findings += check_temporal_rules(tables, as_of)
    findings += check_beneficiary_consistency(tables)
    return sorted(findings, key=lambda f: (f.severity, f.check, f.table, f.record_id, f.column))


def load_profile(data_dir: Path) -> dict[str, object]:
    profile = json.loads((data_dir / "DATASET_PROFILE.json").read_text(encoding="utf-8"))
    assert isinstance(profile, dict)
    return profile


def snapshot_date(profile: dict[str, object]) -> date | None:
    """The dataset's declared snapshot date, if the profile defines one."""
    value = profile.get("snapshot_date")
    return date.fromisoformat(value) if isinstance(value, str) else None


def build_summary(data_dir: Path, as_of: date | None = None) -> dict[str, object]:
    """Profile ``data_dir/raw``. ``as_of`` defaults to the profile's ``snapshot_date``."""
    headers, tables = load_tables(data_dir / "raw")
    profile = load_profile(data_dir)
    as_of = as_of or snapshot_date(profile)
    if as_of is None:
        raise ValueError(
            "No reference date: pass --as-of YYYY-MM-DD or set snapshot_date in "
            f"{data_dir / 'DATASET_PROFILE.json'}"
        )
    expected = profile["counts"]
    assert isinstance(expected, dict)
    findings = run_checks(headers, tables, as_of)
    actual = {name: len(rows) for name, rows in tables.items()}
    return {
        "dataset_version": profile.get("version"),
        "as_of": as_of.isoformat(),
        "allocation_tolerance": str(ALLOCATION_TOLERANCE),
        "row_counts": {
            name: {
                "expected": expected.get(name),
                "actual": actual[name],
                "matches": expected.get(name) == actual[name],
            }
            for name in SPECS
        },
        "finding_counts": {
            "ERROR": sum(1 for f in findings if f.severity == ERROR),
            "WARNING": sum(1 for f in findings if f.severity == WARNING),
            "by_check": dict(sorted(Counter(f"{f.severity}:{f.check}" for f in findings).items())),
        },
        "statistics": describe(tables),
        "findings": [asdict(f) for f in findings],
    }


CHECK_DESCRIPTIONS = {
    "header": "CSV header contains exactly the contract columns.",
    "required_value": "Every contract column is populated.",
    "whitespace": "Values carry no leading/trailing whitespace (flagged, never trimmed).",
    "duplicate_key": "Primary keys are unique within the file.",
    "id_format": "Identifiers match their documented string pattern.",
    "date_format": "Dates are strict ISO-8601 YYYY-MM-DD and real calendar dates.",
    "decimal_format": "Amounts parse as Decimal (never float).",
    "negative_amount": "Amounts are non-negative.",
    "decimal_precision": "Amounts have at most 2 decimal places.",
    "integer_format": "Integer-like amounts are whole non-negative numbers.",
    "boolean_format": "Booleans are exactly 'true' or 'false'.",
    "vocabulary": "Status/type values belong to the declared vocabulary.",
    "foreign_key": "Every reference resolves to an existing parent record.",
    "paid_exceeds_requested": "paid_amount <= requested_amount.",
    "claim_payment_status": "PAID => paid_amount > 0; any other status => paid_amount = 0.",
    "allocation_range": "Each beneficiary allocation is in (0, 100].",
    "allocation_total": "Allocations per policy sum to 100 within tolerance.",
    "policy_without_beneficiary": "Every policy designates at least one beneficiary.",
    "future_date": "Dates are not after the dataset snapshot date.",
    "claim_before_issue": "Claims are not submitted before the policy issue date.",
    "minor_policyholder": f"Policyholder is at least {ADULT_AGE} at issue date.",
    "beneficiary_name_mismatch": "Denormalised beneficiary_name matches the referenced customer.",
    "beneficiary_is_insured": "The beneficiary is not the insured person on the same policy.",
}


def render_markdown(summary: dict[str, object], examples_per_check: int = 5) -> str:
    """Render a deterministic human-readable report from the JSON summary."""
    rc = summary["row_counts"]
    fc = summary["finding_counts"]
    stats = summary["statistics"]
    findings = summary["findings"]
    assert isinstance(rc, dict) and isinstance(fc, dict) and isinstance(stats, dict)
    assert isinstance(findings, list)

    lines = [
        "# Dataset Quality Report — Milestone 0",
        "",
        "Generated by `python -m insuregraph.profiling`. Do not edit by hand; regenerate instead.",
        "",
        f"- **Dataset version:** {summary['dataset_version']}",
        f"- **As-of (snapshot) date:** {summary['as_of']}",
        f"- **Allocation tolerance:** ±{summary['allocation_tolerance']} percentage points",
        f"- **Errors:** {fc['ERROR']}  |  **Warnings:** {fc['WARNING']}",
        "- **Source data modified:** no (read-only profiling)",
        "",
        "## Row counts vs `DATASET_PROFILE.json`",
        "",
        "| Table | Expected | Actual | Match |",
        "|---|---:|---:|:---:|",
    ]
    for name, c in rc.items():
        lines.append(
            f"| {name} | {c['expected']} | {c['actual']} | {'✅' if c['matches'] else '❌'} |"
        )

    lines += [
        "",
        "## Check results",
        "",
        "| Check | Rule | Errors | Warnings |",
        "|---|---|---:|---:|",
    ]
    by_check: dict[str, Counter[str]] = defaultdict(Counter)
    for f in findings:
        by_check[f["check"]][f["severity"]] += 1
    for check, desc in CHECK_DESCRIPTIONS.items():
        c = by_check.get(check, Counter())
        lines.append(f"| `{check}` | {desc} | {c[ERROR]} | {c[WARNING]} |")

    if findings:
        lines += ["", "## Findings (examples)", ""]
        grouped: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
        for f in findings:
            grouped[(f["severity"], f["check"])].append(f)
        for (severity, check), items in grouped.items():
            lines.append(f"### {severity} · `{check}` — {len(items)} record(s)")
            lines.append("")
            for f in items[:examples_per_check]:
                lines.append(f"- `{f['table']}` `{f['record_id']}` `{f['column']}`: {f['message']}")
            if len(items) > examples_per_check:
                lines.append(f"- … {len(items) - examples_per_check} more in the JSON summary")
            lines.append("")

    rel = stats["relationships"]
    lines += ["", "## Relationship facts", "", "| Fact | Value |", "|---|---:|"]
    for key, value in rel.items():
        lines.append(f"| {key.replace('_', ' ')} | {value} |")

    lines += ["", "## Per-table profile", ""]
    for name, t in stats["tables"].items():
        lines += [f"### {name} ({t['rows']} rows)", ""]
        lines += ["| Column | Blank | Distinct |", "|---|---:|---:|"]
        for col, blanks in t["blank_counts"].items():
            lines.append(f"| {col} | {blanks} | {t['distinct_counts'][col]} |")
        for col, dist in t["vocab_distribution"].items():
            pretty = ", ".join(f"{k}: {v}" for k, v in dist.items())
            lines.append(f"\n- **{col}:** {pretty}")
        for col, r in {**t["date_ranges"], **t["amount_ranges"]}.items():
            if r:
                lines.append(f"- **{col} range:** {r['min']} → {r['max']}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Profile the InsureGraph synthetic CSVs.")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--out-dir", type=Path, default=Path("reports"))
    parser.add_argument(
        "--as-of",
        type=date.fromisoformat,
        default=None,
        help="Reference date for future-date checks (YYYY-MM-DD). "
        "Defaults to snapshot_date in DATASET_PROFILE.json.",
    )
    parser.add_argument(
        "--fail-on-error",
        action="store_true",
        help="Exit with status 1 if any ERROR finding exists.",
    )
    args = parser.parse_args(argv)

    summary = build_summary(args.data_dir, args.as_of)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.out_dir / "dataset_quality_summary.json"
    md_path = args.out_dir / "dataset_quality_report.md"
    json_path.write_text(json.dumps(summary, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    md_path.write_text(render_markdown(summary), encoding="utf-8")

    fc = summary["finding_counts"]
    assert isinstance(fc, dict)
    print(f"Wrote {md_path} and {json_path}")
    print(f"Errors: {fc['ERROR']}  Warnings: {fc['WARNING']}")
    for key, n in fc["by_check"].items():
        print(f"  {key}: {n}")
    return 1 if args.fail_on_error and fc["ERROR"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
