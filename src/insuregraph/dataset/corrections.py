"""Deterministic correction pass: synthetic dataset v1.0.0 -> v1.1.0.

The original generator for v1.0.0 is not available, so v1.1.0 is produced by applying explicit,
rule-based corrections to the frozen v1.0.0 archive. Only records violating an agreed business
rule are changed; every change is logged with old and new values.

Business rules enforced (see docs/decisions/ADR-0001-claim-and-policyholder-rules.md):

1. ``policyholder_adult``   — policyholder is >= 18 on the policy issue date.
   Fix: reassign the policyholder to an adult customer. The (possibly minor) insured is kept.
2. ``claim_date_window``    — issue_date <= submitted_date <= snapshot date.
   Fix: draw a new submitted_date uniformly from that window.
3. ``claim_payment_status`` — only PAID claims carry a paid_amount; all others have 0.00.
   Fix: set paid_amount to 0.00 for non-PAID claims.

Determinism: each record gets its own RNG seeded with ``f"{SEED}:{rule}:{record_id}"``.
Python seeds ``random.Random`` from a str via SHA-512, so results are identical across runs
and machines and do not depend on row order.

Run:
    python -m insuregraph.dataset.corrections \
        --input data/archive/v1.0.0 --output data/raw --log data/CORRECTIONS_v1.1.0.csv
"""

from __future__ import annotations

import argparse
import copy
import csv
import random
from dataclasses import astuple, dataclass, fields
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from insuregraph.profiling import (
    ADULT_AGE,
    SPECS,
    Tables,
    age_on,
    load_tables,
    parse_decimal,
    parse_iso_date,
)

SEED = 742026
SNAPSHOT_DATE = date(2026, 12, 31)
ZERO_AMOUNT = "0.00"


class CorrectionError(ValueError):
    """Raised when a violation cannot be corrected without guessing."""


@dataclass(frozen=True)
class Correction:
    """One field changed in one record, and the rule that required it."""

    table: str
    record_id: str
    field: str
    old_value: str
    new_value: str
    rule: str


def record_rng(rule: str, record_id: str) -> random.Random:
    """Independent, reproducible RNG per (rule, record)."""
    return random.Random(f"{SEED}:{rule}:{record_id}")


def _require_date(value: str, what: str) -> date:
    parsed = parse_iso_date(value)
    if parsed is None:
        raise CorrectionError(f"{what}: {value!r} is not a valid ISO date; fix input first")
    return parsed


# --------------------------------------------------------------------------------------
# Rules — each mutates ``tables`` in place and returns the corrections it made
# --------------------------------------------------------------------------------------


def correct_policyholder_age(tables: Tables) -> list[Correction]:
    """Reassign minor policyholders to an adult customer; keep the insured unchanged.

    Candidate adults are customers aged >= 18 on the issue date, excluding the insured
    (so the corrected policy demonstrates the 'adult owner, minor insured' pattern).
    Candidates are sorted by ID before the seeded choice, so the pick is deterministic.
    """
    rule = "policyholder_adult"
    dob = {
        c["customer_id"]: _require_date(c["date_of_birth"], f"customer {c['customer_id']}")
        for c in tables["customers"]
    }
    corrections = []
    for policy in tables["policies"]:
        pid = policy["policy_id"]
        issue = _require_date(policy["issue_date"], f"policy {pid}")
        holder = policy["policyholder_customer_id"]
        if age_on(dob[holder], issue) >= ADULT_AGE:
            continue
        candidates = sorted(
            cid
            for cid, born in dob.items()
            if age_on(born, issue) >= ADULT_AGE and cid != policy["insured_customer_id"]
        )
        if not candidates:
            raise CorrectionError(f"policy {pid}: no adult customer available on {issue}")
        new_holder = record_rng(rule, pid).choice(candidates)
        policy["policyholder_customer_id"] = new_holder
        corrections.append(
            Correction("policies", pid, "policyholder_customer_id", holder, new_holder, rule)
        )
    return corrections


def correct_claim_dates(tables: Tables, snapshot: date) -> list[Correction]:
    """Move claims dated outside [issue_date, snapshot] to a uniform date inside it."""
    rule = "claim_date_window"
    issued = {
        p["policy_id"]: _require_date(p["issue_date"], f"policy {p['policy_id']}")
        for p in tables["policies"]
    }
    corrections = []
    for claim in tables["claims"]:
        cid = claim["claim_id"]
        issue = issued[claim["policy_id"]]
        submitted = _require_date(claim["submitted_date"], f"claim {cid}")
        if issue <= submitted <= snapshot:
            continue
        if issue > snapshot:
            raise CorrectionError(
                f"claim {cid}: policy issued {issue}, after snapshot {snapshot}; "
                "no valid claim date exists"
            )
        offset = record_rng(rule, cid).randint(0, (snapshot - issue).days)
        new_date = (issue + timedelta(days=offset)).isoformat()
        claim["submitted_date"] = new_date
        corrections.append(
            Correction("claims", cid, "submitted_date", submitted.isoformat(), new_date, rule)
        )
    return corrections


def correct_claim_payments(tables: Tables) -> list[Correction]:
    """Zero the paid_amount of non-PAID claims. A PAID claim with 0 cannot be fixed safely."""
    rule = "claim_payment_status"
    corrections = []
    for claim in tables["claims"]:
        cid, status, paid_text = claim["claim_id"], claim["claim_status"], claim["paid_amount"]
        paid = parse_decimal(paid_text)
        if paid is None:
            raise CorrectionError(f"claim {cid}: paid_amount {paid_text!r} is not a decimal")
        if status == "PAID":
            if paid <= Decimal(0):
                raise CorrectionError(
                    f"claim {cid}: PAID with paid_amount {paid_text}; the paid amount is "
                    "unknown and will not be invented"
                )
            continue
        if paid != Decimal(0):
            claim["paid_amount"] = ZERO_AMOUNT
            corrections.append(
                Correction("claims", cid, "paid_amount", paid_text, ZERO_AMOUNT, rule)
            )
    return corrections


def apply_corrections(
    tables: Tables, snapshot: date = SNAPSHOT_DATE
) -> tuple[Tables, list[Correction]]:
    """Return a corrected deep copy of ``tables`` plus the ordered correction log.

    The input is never mutated. Rule order is fixed; the rules touch disjoint fields, so the
    order does not change the result, but a fixed order keeps the log stable.
    """
    corrected = copy.deepcopy(tables)
    log = (
        correct_policyholder_age(corrected)
        + correct_claim_dates(corrected, snapshot)
        + correct_claim_payments(corrected)
    )
    return corrected, log


# --------------------------------------------------------------------------------------
# I/O
# --------------------------------------------------------------------------------------


def write_tables(out_dir: Path, tables: Tables) -> None:
    """Write CSVs exactly in the source format.

    Contract column order, CRLF line endings (RFC 4180, as in the source), minimal quoting.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, rows in tables.items():
        with (out_dir / f"{name}.csv").open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(SPECS[name].columns), lineterminator="\r\n")
            writer.writeheader()
            writer.writerows(rows)


def write_log(path: Path, log: list[Correction]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, lineterminator="\r\n")
        writer.writerow([f.name for f in fields(Correction)])
        writer.writerows(astuple(c) for c in log)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Apply v1.0.0 -> v1.1.0 dataset corrections.")
    parser.add_argument("--input", type=Path, default=Path("data/archive/v1.0.0"))
    parser.add_argument("--output", type=Path, default=Path("data/raw"))
    parser.add_argument("--log", type=Path, default=Path("data/CORRECTIONS_v1.1.0.csv"))
    parser.add_argument("--snapshot", type=date.fromisoformat, default=SNAPSHOT_DATE)
    args = parser.parse_args(argv)

    if args.input.resolve() == args.output.resolve():
        parser.error("--input and --output must differ; the archive is read-only")

    _, tables = load_tables(args.input)
    corrected, log = apply_corrections(tables, args.snapshot)
    write_tables(args.output, corrected)
    write_log(args.log, log)

    by_rule: dict[str, int] = {}
    for c in log:
        by_rule[c.rule] = by_rule.get(c.rule, 0) + 1
    print(f"Read {args.input}, wrote {args.output} and {args.log}")
    print(f"Corrections: {len(log)}")
    for rule, n in sorted(by_rule.items()):
        print(f"  {rule}: {n}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
