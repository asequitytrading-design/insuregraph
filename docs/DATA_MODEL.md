# Data Model and Data Dictionary

## Entity relationship overview

```mermaid
erDiagram
  CUSTOMER ||--o{ POLICY : policyholder_for
  CUSTOMER ||--o{ POLICY : insured_on
  PRODUCT ||--o{ POLICY : product_for
  POLICY ||--o{ CLAIM : has
  POLICY ||--|{ BENEFICIARY : designates
  CUSTOMER ||--o{ BENEFICIARY : beneficiary_person
```

A customer may be policyholder, insured, both, or neither. A beneficiary row references both a policy and a customer. In the first Neo4j representation, a Beneficiary node is retained as a designation record and linked to its Customer.

## CSV contracts

### customers.csv
- `customer_id` (string, primary key)
- `first_name`, `last_name` (string)
- `date_of_birth` (ISO date)
- `email`, `phone` (synthetic placeholders)
- `city`, `state`, `country`, `occupation` (string)
- `annual_income` (non-negative integer-like amount in INR)
- `customer_status` (ACTIVE or INACTIVE)
- `consent_marketing` (boolean text true/false)

### products.csv
- `product_id` (string, primary key)
- `product_name`, `description` (string)
- `product_type` (LIFE, CRITICAL_ILLNESS, DISABILITY)

### policies.csv
- `policy_id` (string, primary key)
- `policy_status` (ACTIVE, LAPSED, MATURED, CANCELLED)
- `issue_date` (ISO date)
- `face_amount`, `annual_premium` (decimal text, INR)
- `product_id` (foreign key to products)
- `policyholder_customer_id`, `insured_customer_id` (foreign keys to customers)
- `currency` (INR)

### claims.csv
- `claim_id` (string, primary key)
- `policy_id` (foreign key to policies)
- `claim_type` (ACCIDENTAL, CRITICAL_ILLNESS, DEATH, DISABILITY)
- `claim_status` (SUBMITTED, UNDER_REVIEW, APPROVED, REJECTED, PAID)
- `submitted_date` (ISO date; `issue_date` ≤ value ≤ snapshot date)
- `requested_amount`, `paid_amount` (decimal text, INR)
- `currency` (INR)

### beneficiaries.csv
- `beneficiary_id` (string, primary key)
- `policy_id` (foreign key to policies)
- `customer_id` (foreign key to customers)
- `beneficiary_name` (string; matches the referenced customer's name)
- `relationship_to_insured` (Spouse, Child, Parent, Sibling, Other)
- `allocation_pct` (decimal text, 0–100)

## Business rules (dataset v1.1.0)

Enforced as `ERROR`s by `python -m insuregraph.profiling` and by `tests/test_dataset_rules.py`.
Rationale and future enhancements: [ADR-0001](decisions/ADR-0001-claim-and-policyholder-rules.md).

| Rule | Definition |
|---|---|
| Snapshot | `snapshot_date` = 2026-12-31 (in `DATASET_PROFILE.json`); no policy or claim date after it |
| Claim date window | `policy.issue_date ≤ claim.submitted_date ≤ snapshot_date` |
| Claim amounts | `0 ≤ paid_amount ≤ requested_amount` |
| Claim payment status | `PAID` ⇒ `paid_amount > 0`; `SUBMITTED`, `UNDER_REVIEW`, `APPROVED`, `REJECTED` ⇒ `paid_amount = 0` |
| Policyholder age | Policyholder has completed ≥ 18 years on `issue_date` (birthday reached, not year difference) |
| Insured / beneficiary age | No age restriction — the insured and beneficiaries may be minors |
| Beneficiary allocation | Per policy, `Σ allocation_pct = 100` (±0.01); each allocation in (0, 100] |

**Simplified claim lifecycle.** `APPROVED` means approved but awaiting payment; `PAID` means
payment disbursed. Decision status and payment status are merged into one field, and only a
single full payment is represented. See ADR-0001 for the planned separation.

## Dataset versions

| Version | Location | Notes |
|---|---|---|
| 1.0.0 | `data/archive/v1.0.0/` | Original; violates the rules above. Do not load. |
| 1.1.0 | `data/raw/` | Current. Produced by `python -m insuregraph.dataset.corrections`; changes in `data/CORRECTIONS_v1.1.0.csv` |

## Where each rule is enforced

| Layer | Module | Scope | On violation |
|---|---|---|---|
| Field types | `insuregraph.domain.types` | One value: ID pattern, ISO date, plain-decimal money (≤ 2 dp), strict `true`/`false`, exact vocabulary | `ValidationError` |
| Record models | `insuregraph.domain.models` | One row: `paid ≤ requested`, payment matches claim status, allocation > 0 | `ValidationError` |
| Readers | `insuregraph.ingestion.readers` | One file: exact header, no ragged rows, unique primary keys; collects all errors with file:line | `DataContractError` |
| Profiling | `insuregraph.profiling` | Whole dataset: foreign keys, claim vs issue date, snapshot date, policyholder age, allocation totals | Report findings (`--fail-on-error` exits 1) |

Models run in Pydantic **strict mode**; all string→type conversion happens in our own
validators. Pydantic's default lax mode would silently accept e.g. `"1704412800"` as a date
and `"yes"` as `true`. `tests/test_domain.py` asserts that models and `profiling.SPECS` describe
the same columns, keys and vocabularies.

## Data semantics

- IDs are strings even when they contain digits.
- Amounts should be parsed using `decimal.Decimal`.
- Dates should be parsed as `datetime.date`.
- Boolean values must be parsed strictly; do not use Python's `bool("false")`.
- Beneficiary allocation is scoped to a policy and should total 100%.
- The sample data is generated for learning, not actuarial realism.
