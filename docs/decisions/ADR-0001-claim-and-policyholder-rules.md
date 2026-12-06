# ADR-0001 — Claim dates, claim payment semantics and policyholder age

- **Status:** Accepted
- **Date:** 2026-12-06
- **Dataset version:** 1.0.0 → 1.1.0

## Context

Milestone 0 profiling of synthetic dataset v1.0.0 found records that are structurally valid but
violate basic insurance-domain logic:

| Finding | Records |
|---|---:|
| Claim submitted before the policy issue date (34 days to ~7 years earlier) | 76 claims |
| `APPROVED` claim already carrying a `paid_amount` | 26 claims |
| Policyholder younger than 18 on the issue date (ages 14–17) | 8 policies |

The original v1.0.0 generator is not available, so the data cannot be regenerated from source.

## Decisions

### 1. Claim dates
- `issue_date ≤ submitted_date ≤ snapshot_date` for every claim.
- The dataset declares a **snapshot date of 2026-12-31** (`snapshot_date` in
  `data/DATASET_PROFILE.json`). No policy or claim may be dated after it.

### 2. Claim payment semantics (simplified lifecycle)

| `claim_status` | Meaning | `paid_amount` |
|---|---|---|
| `SUBMITTED` | Received | `= 0` |
| `UNDER_REVIEW` | Being assessed | `= 0` |
| `APPROVED` | Approved, **awaiting payment** | `= 0` |
| `REJECTED` | Declined | `= 0` |
| `PAID` | Payment disbursed | `> 0` |

Always: `paid_amount ≤ requested_amount`.

This deliberately merges two concepts — the **claim decision** and the **payment** — into one
status. It is a learning simplification, not how claims systems usually work.

### 3. Policyholder age
- The **policyholder** must be at least 18 on the policy issue date.
- Age is the number of **completed years** between `date_of_birth` and `issue_date`, not
  `issue_year − birth_year`. A 29 February birthday is reached on 1 March in non-leap years.
- The **insured** and **beneficiaries** may be minors. No age rule is applied to them.

### 4. How the data was corrected
v1.1.0 is produced by a deterministic correction pass over the frozen v1.0.0 archive
(`python -m insuregraph.dataset.corrections`), rather than by a new generator:

| Rule | Correction |
|---|---|
| `claim_date_window` | New `submitted_date` drawn uniformly from `[issue_date, 2026-12-31]` |
| `claim_payment_status` | `paid_amount` set to `0.00` for non-`PAID` claims |
| `policyholder_adult` | Policyholder reassigned to a customer aged ≥ 18 on the issue date (not the insured); the insured is unchanged |

Each correction uses an RNG seeded with `742026:<rule>:<record_id>`, so output is reproducible
and independent of row order. Every change is logged in `data/CORRECTIONS_v1.1.0.csv`.

A PAID claim with a zero amount, or a policy issued after the snapshot, is **refused** rather
than repaired, because the correct value cannot be derived without inventing facts.

### 5. Invalid records
Invalid records are removed from `data/raw/`. Representative originals are preserved in
`tests/fixtures/negative/v1.0.0_rule_violations/` as negative test fixtures (and as the basis
for non-conforming SHACL fixtures in Milestone 4).

## Alternatives considered

| Alternative | Why not chosen |
|---|---|
| Write a new full generator | Would change every customer, policy and amount; invalidates Lab 01 work and notes |
| Keep v1.0.0 and document the defects | Leaves known-impossible facts in the graph and in RAG answers |
| Exclude invalid records at load time | Removes 76 of 189 claims; distorts claim analysis |
| Relabel paid `APPROVED` claims as `PAID` | Changes status distribution; zeroing matches "awaiting payment" |
| Change a minor policyholder's date of birth | Customer may appear on other policies; reassigning ownership is local to the policy |

## Consequences

- 110 field changes across 8 policies and 92 claims. Customers, products and beneficiaries are
  untouched.
- 6 of the 8 corrected policies previously had the same minor as holder and insured; they now
  demonstrate the "adult policyholder, minor insured" pattern.
- Relationship facts shift: policies with a different holder and insured 100 → 106; customers
  holding more than one policy 120 → 122; customers with no policy role 15 → 16 (CUST0100 was
  only ever the minor policyholder of POL00112).
- 26 claims no longer carry a payment: total paid falls from ₹193,656,398.07 to
  ₹126,896,686.46, and claims with a payment from 83 to 57 (exactly the 57 `PAID` claims).
- These rules are now enforced as `ERROR`s by `insuregraph.profiling` and by
  `tests/test_dataset_rules.py`. They are **not yet** in the ontology or SHACL shapes.

## Future enhancements

1. **Separate decision and payment.** Model `decisionStatus` (e.g. PENDING, APPROVED,
   REJECTED) and `paymentStatus` (e.g. NOT_DUE, SCHEDULED, PARTIALLY_PAID, PAID) independently.
2. **Partial and multiple payments.** Introduce `ClaimPayment` transactions (amount, date,
   reference) with `Σ payments ≤ approved amount`, instead of a single `paid_amount`.
3. **Guardian / LegalRepresentative role.** For parent- or guardian-arranged policies on a
   minor, add a distinct party role rather than allowing a minor policyholder.
4. **Status history.** Represent lifecycle changes as events (consistent with Lab 02's note
   that functional `policyStatus` describes a current-state snapshot).
5. Carry these rules into SHACL (Milestone 4) — e.g. `sh:lessThanOrEquals` for
   `paid_amount ≤ requested_amount` and SPARQL-based constraints for cross-entity date and age
   rules — and decide which, if any, belong in OWL.
