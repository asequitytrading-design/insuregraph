# Structured Graph Query Pack

Milestone 6. The golden questions GQ-001…GQ-014, plus three exploration queries, as runnable
Cypher. Each is checked against an answer computed independently from the CSVs. This is the
verified **structured-graph foundation** that later GraphRAG work is compared against.

| | Where |
|---|---|
| Queries (paste into Neo4j Browser after `:use insuregraph`) | `queries/golden/<ID>.cypher` |
| Expected answers (Python, from the validated records) | `src/insuregraph/queries/oracle.py` |
| Runner and file checks | `src/insuregraph/queries/pack.py` |
| Report: question, definition, Cypher, expected rows | `reports/golden_questions.md` |
| Run against the live graph (read-only) | `insuregraph neo4j golden [--only ID…] [--report …]` |

```mermaid
flowchart LR
  F["queries/golden/*.cypher<br/>header: id, question, definition,<br/>params, case, concepts"] --> R["run_pack<br/>(read-only)"]
  G[(Neo4j insuregraph)] --> R
  D["validated Dataset"] --> O["oracle<br/>(plain Python)"]
  O --> R
  R --> V{"rows equal?"}
  V -- all --> REP["reports/golden_questions.md"]
```

## 1. How a query file looks

```cypher
// id: GQ-004
// question: Which claims were submitted under policy POL00001?
// definition: Claims at the end of the policy's HAS_CLAIM edges. POL00001 has none, so the
//             query is also checked on POL00012 (two claims): an empty answer alone proves little.
// params: {"policy_id": "POL00001"}
// case: {"policy_id": "POL00012"}
// concepts: MATCH, empty results are answers too, ORDER BY
MATCH (p:Policy {policy_id: $policy_id})-[:HAS_CLAIM]->(cl:Claim)
RETURN cl.claim_id AS claim_id, cl.claim_type AS claim_type, cl.submitted_date AS submitted_date
ORDER BY claim_id
```

The loader enforces some rules on every file (tested):
- it is read-only, with no `CREATE`, `MERGE`, `SET`, `DELETE` and so on;
- business IDs are `$parameters`, never literals;
- the `id` matches the file name;
- every query has at least one case with a non-empty answer.

## 2. Precise definitions: the hard part of a golden question

| Question | Ambiguity | Definition used |
|---|---|---|
| GQ-004/005 claims of POL00001 | POL00001 has no claims, so a broken query also returns nothing | keep the question; add the case POL00012 (2 claims) |
| GQ-008 "customers in Bengaluru" | policyholder or insured? | the **policyholder** (OWNED_BY): 15 policies; the insured reading gives 10 |
| GQ-013 "no policy relationship" | do beneficiary designations count? | yes ("no incoming role relationship"): **16**; holder/insured only would give 74 |
| EX-003 network of CUST0001 | CUST0001 insures themselves, so the answer is empty | main case CUST0023 (2-hop and 4-hop neighbours); CUST0001 kept as an empty case |

## 3. Cypher used, and what each part does

| Concept | Where | What it does |
|---|---|---|
| `MATCH` with direction | all | `(c)<-[:OWNED_BY]-(p)` follows the stored edge direction; the wrong direction matches nothing |
| Lookup on a constrained key | GQ-001…007 | `{policy_id: $policy_id}` uses the uniqueness constraint's index |
| Two patterns on one node | GQ-002, GQ-010 | `holder <> insured` compares node identity |
| `OPTIONAL MATCH` | GQ-007 | keeps the policy row even with no designations (`count(b) = 0`, `sum` → `null` → `coalesce` 0) |
| `WITH` | GQ-007, GQ-009 | ends one query stage and passes chosen variables on; aggregation happens here |
| Aggregation + filter | GQ-009 | `WITH c, count(p) AS policies WHERE policies > 1` is like SQL `GROUP BY … HAVING` |
| Implicit grouping | GQ-014 | non-aggregated columns in `RETURN` are the grouping keys |
| Anti-match | GQ-012, GQ-013 | `WHERE NOT EXISTS { pattern }`; relationship alternatives `[:A\|B\|C]` |
| `UNION ALL` | EX-001 | stacks the results of three role patterns |
| `COLLECT { … }` subquery | EX-001, EX-002 | builds a sorted list per row without changing the row count |
| Variable-length path | EX-003 | `[:OWNED_BY\|COVERS*2..4]` matches 2 to 4 hops, undirected; `min(length(path))` gives the distance |

Variable-length patterns in Cypher never reuse a relationship within one path. On this
customer–policy graph, "a path of 2..4 edges exists" is the same as "shortest distance ≤ 4".
That is why the oracle can use a plain breadth-first search.

## 4. How well the pack detects mistakes

Each mutation was run live with `insuregraph neo4j golden --only <ID>`:

| Mutation | Result |
|---|---|
| GQ-010 `holder <> insured` → `=` | FAIL: 324 rows instead of 106 |
| GQ-009 `policies > 1` → `>= 1` | FAIL: 247 rows instead of 122 |
| GQ-013 drop `IS_PERSON` | FAIL: 74 rows instead of 16 |
| GQ-008 `OWNED_BY` → `COVERS` | FAIL: 10 rows instead of 15 |
| EX-003 `*2..4` → `*2` | FAIL on CUST0023 (loses the 4-hop neighbour); the empty CUST0001 case cannot tell |
| GQ-007 `OPTIONAL MATCH` → `MATCH` | **not detected**: every policy in dataset 1.1.0 has a designation, so the two behave the same on this data |

**Known limit:** the pack can only detect mistakes the data can reveal. The `OPTIONAL MATCH` in
GQ-007 matters for a policy without beneficiaries, which is a SHACL Warning case that does not
occur in 1.1.0. Revisit when the dataset or the document corpus adds one.

## 5. Results (2026-12-12, database `insuregraph`)

`insuregraph neo4j golden`: **21/21 cases match** (17 queries; 4 have an extra case).
`reports/golden_questions.md` holds every expected answer.

## 6. The link pack (M12d, `queries/links/`)

Same format and rules as the structured pack (read-only, parameters only, an oracle per query),
run by `insuregraph neo4j golden-links`. The oracle (`queries.link_oracle`) is computed in Python
from the offline rows the M12 loaders use, so a match proves the graph holds exactly what was
derived; whether the extraction itself is right is measured against the gold in M11.

| ID | Question | Cases |
|---|---|---|
| LX-001 | Which concepts do the clauses of the wording governing a policy define, exclude or mention, and under which root class? (the M12 acceptance traversal) | POL00333 (21 rows), POL00199 (24), POL00242 (11) |
| LX-002 | Which disability definition applies to a policy? | POL00333 → OwnOccupation (v1), POL00199 → OwnOccupation (v2), POL00036 → AnyOccupation |

**Result (2026-12-13):** 6/6 cases match.
