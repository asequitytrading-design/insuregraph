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

**Status (Milestone 6):** GQ-001…GQ-014 are answered from the Neo4j graph by
`queries/golden/<ID>.cypher`, each with a precise definition and an expected answer computed
from the CSVs. `insuregraph neo4j golden` runs them, and `reports/golden_questions.md` lists
the answers. See `docs/QUERY_PACK.md`, which also records how ambiguous questions were
defined (GQ-008, GQ-013). GQ-015 needs the document corpus (M7+).

**Status (Milestone 7):** the document golden questions GQ-015…GQ-019 have gold answers in
`corpus/gold/document_questions.json`. Each case has the expected answer, the facts that must
appear in the evidence, and the exact evidence clauses (document, version, clause ID).
Version-aware cases name a policy, and the validator checks that the cited wording was in force
on its issue date. GQ-019 is an abstention case. GQ-020 (access control) belongs to M13.
