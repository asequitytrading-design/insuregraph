# Negative fixture — v1.0.0 rule violations

Real records copied verbatim from `data/archive/v1.0.0/`, plus every parent record they
reference so that foreign keys and beneficiary allocations stay valid. Each defect is isolated:

| Record | Rule violated | v1.0.0 value |
|---|---|---|
| `CLM00002` | `claim_before_issue` | submitted 2020-08-13, policy issued 2024-03-22 |
| `CLM00013` | `claim_payment_status` | APPROVED with paid_amount > 0 |
| `POL00319` | `minor_policyholder` | policyholder aged 14 at issue |

Used by `tests/test_dataset_rules.py` now, and as the source for non-conforming RDF/SHACL
fixtures in Milestone 4. Do not "fix" this data — it is deliberately invalid.
