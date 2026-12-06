# Golden Questions — Starter Evaluation Set

Use structured graph facts first; document questions become testable after the document corpus milestone.

| ID | Question | Expected evidence |
|---|---|---|
| GQ-001 | Which policies are owned by customer CUST0001? | Policy IDs + OWNED_BY path |
| GQ-002 | Who is insured under policy POL00001? | COVERS relationship + customer |
| GQ-003 | Which product is associated with policy POL00001? | ISSUED_AS + Product |
| GQ-004 | Which claims were submitted under policy POL00001? | HAS_CLAIM + claim fields |
| GQ-005 | What is the status and requested amount of each claim under policy POL00001? | Claim status and requested amount |
| GQ-006 | Who are the beneficiaries and their allocations for policy POL00001? | DESIGNATES + beneficiary/customer + allocation |
| GQ-007 | Do beneficiary allocations for policy POL00001 total 100%? | Allocation values and sum |
| GQ-008 | Find active policies for customers in Bengaluru. | Policy status + customer city |
| GQ-009 | Which customers hold more than one policy? | Aggregated OWNED_BY relationship |
| GQ-010 | Which policies have different policyholder and insured customers? | OWNED_BY vs COVERS endpoints |
| GQ-011 | Which claims are under review? | Claim status |
| GQ-012 | Which policies have no claims? | Optional relationship / anti-match |
| GQ-013 | Which customer records have no policy relationship? | Customer with no incoming role relationship |
| GQ-014 | Which products occur in the portfolio? | ISSUED_AS + Product |
| GQ-015 | What does own-occupation disability mean in the policy wording? | Document chunk, source version and section |

For each question, later add expected entity IDs, expected relationship path, answer facts, evidence IDs and scoring rubric.
