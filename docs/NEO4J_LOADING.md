# Neo4j Loading

Milestone 5. Loads the validated dataset into Neo4j as the operational property graph.
Commands: `insuregraph neo4j check` (read-only), `insuregraph neo4j load [--dry-run]`,
`insuregraph neo4j verify` (read-only).

## 1. Source of the load

Neo4j is loaded from the **validated Python `Dataset`** with the official driver. The load
runs only after the quality gate passes and the RDF built from the same data conforms to SHACL,
so only data that conforms to SHACL reaches Neo4j. Loading through neosemantics (n10s) is
deliberately deferred (`docs/ARCHITECTURE.md`); it is an open question in the M4 GPT sync.

## 2. M5a — read-only connection check

`insuregraph neo4j check` connects with the `.env` settings and changes nothing:

- verifies connectivity and authentication (clear messages for a bad password or a stopped
  server; the password is never printed);
- reports the server version and edition, and whether the configured database exists and is
  online (it never creates one);
- inventories the database: node labels, relationship types and constraints.

Every Cypher statement is listed in `READ_QUERIES` (`src/insuregraph/graph/neo4j_check.py`),
and a test rejects any write clause. `RoutingControl.READ` only routes queries in a cluster;
it is **not** access control, so the guarantee comes from the queries themselves.

### First run (2026-12-12)

```
Connected to 127.0.0.1:7687 (Neo4j/2026.10.2, enterprise 2026.10.2)
Database 'neo4j': status online, 20 nodes
  Labels: Beneficiary=2, Claim=5, Customer=5, Policy=5, Product=3
  Relationships: COVERS=5, DESIGNATES=2, HAS_CLAIM=5, ISSUED_AS=5, OWNED_BY=5
  Constraints: uniqueness on the five *_id properties
```

The default `neo4j` database holds the **Lab 01 graph**. It has the same labels and
relationship types as our model, but a different property schema (`name` rather than
`first_name`/`last_name`, `share_pct`, IDs such as `C001`/`P1001`). One ID overlaps the dataset:
`PR_TERM20`. Loading into this database would:

- `MERGE` onto Lab 01's `PR_TERM20` node and mix two property schemas on it;
- make the "counts reconcile to the CSVs" check fail (e.g. 355 customers, not 350);
- make Lab 01 work hard to keep apart from the real load.

**Decision (2026-12-12, learner):** load into a **separate database `insuregraph`** on the same
Enterprise server. Lab 01 stays untouched in `neo4j`, and counts reconcile without exclusions.
The learner creates the database (one admin command, or Neo4j Desktop's *Create database*) and
sets `NEO4J_DATABASE=insuregraph` in `.env`. The loader never creates or drops databases.

Alternatives rejected:
- *Load alongside Lab 01:* mixed schemas on `PR_TERM20`, and every check would need exclusions.
- *Clear Lab 01:* destructive, and not needed.

### After creating `insuregraph` (2026-12-12)

```
Connected to 127.0.0.1:7687 (Neo4j/2026.10.2, enterprise 2026.10.2)
Database 'insuregraph': status online, 0 nodes
  Labels: none
  Relationships: none
  Constraints: none
The database is empty.
```

This is the starting state for M5b: an empty, dedicated database with no constraints yet.

## 3. M5b — the graph model

```mermaid
graph LR
  P((Policy)) -- ISSUED_AS --> PR((Product))
  P -- OWNED_BY --> C((Customer))
  P -- COVERS --> C
  P -- HAS_CLAIM --> CL((Claim))
  P -- DESIGNATES --> B((Beneficiary))
  B -- IS_PERSON --> C
```

- Each node is keyed by its business ID (`customer_id`, `policy_id`, …). A uniqueness
  constraint `insuregraph_<label>_<key>_unique` exists for each.
- `OWNED_BY` means policyholder and `COVERS` means insured; they may point at the same customer.
  `Beneficiary` is a designation record (D2). `IS_PERSON` links it to the customer.
- **Money is stored as integer minor units** (`face_amount_minor`, `paid_amount_minor`, …; paise
  for INR) and **allocations as basis points** (`allocation_bp`; 10000 = 100%). Neo4j has no
  decimal type, and floats are inexact (53.69 + 46.31 = 100.00000000000001). The conversion is
  exact; a value with more than 2 decimal places is refused, never rounded.
- Dates are Cypher `DATE` values. `email` and `phone` are not loaded (data minimisation).

## 4. M5b — loading

`insuregraph neo4j load` (`--dry-run` validates and plans without writing; `--batch-size`,
default 500):

1. **Validate offline:** quality gate, RDF build, SHACL. Any failure means nothing is
   written, and no connection is opened.
2. **Guard the target (read-only):** refuse `system` and `neo4j` (Lab 01), a database that is
   not online, or one holding labels/relationship types outside this model.
3. **Constraints first** (`CREATE CONSTRAINT … IF NOT EXISTS`).
4. **Nodes, then relationships, in batches**, each batch one managed transaction:
   ```cypher
   UNWIND $rows AS row
   MERGE (n:Policy {policy_id: row.key})
   SET n += row.props
   ```
   ```cypher
   UNWIND $rows AS row
   MATCH (a:Policy {policy_id: row.start})
   MATCH (b:Customer {customer_id: row.end})
   MERGE (a)-[r:OWNED_BY]->(b)
   ```
   If a relationship batch matches fewer rows than it sent, an endpoint is missing and the load
   stops. Labels and types come from code constants (Cypher cannot parameterise them); every
   value is a parameter.
5. **Verify (read-only):** `insuregraph neo4j verify` runs the same checks on its own.

### Live results (2026-12-12, database `insuregraph`)

| Run | Nodes created | Relationships created | Constraints | Properties set | Verification |
|---|---:|---:|---:|---:|---|
| 1 | 1,533 | 2,595 | 5 | 11,542 | PASS (12 counts, 19 integrity checks) |
| 2 | **0** | **0** | **0** | 10,009 | PASS |

The driver asks the server for WARNING-level notifications and above only. On a re-run, Neo4j
reports each `CREATE CONSTRAINT … IF NOT EXISTS` as "already exists, no effect" (INFORMATION).
That is expected, and it buried the output until the learner's run 3 showed it.

The second run is the idempotency proof: nothing new is created. It still reports properties
set, because `SET n += props` rewrites unchanged values and Neo4j counts each write. 11,542 =
10,009 + 1,533: in run 1, `MERGE` also set the 1,533 keys. Idempotent means the same end
state, not "no work". Lab 01 in `neo4j` was unchanged afterwards (20 nodes).

Integrity checks:
- every node has its key, and no key appears twice;
- every policy has exactly one `OWNED_BY`, `COVERS` and `ISSUED_AS`;
- every claim has exactly one incoming `HAS_CLAIM`;
- every designation has exactly one incoming `DESIGNATES` and one `IS_PERSON`;
- the number of customers with no relationship equals what the CSVs imply;
- no policy's allocations differ from 10000 bp;
- the sample traversal for `CLM00001` returns the dataset's policyholder, policy, product,
  status and amount.

## 5. Try it in Neo4j Browser (`:use insuregraph`)

```cypher
// A customer's policies, products and claims
MATCH (c:Customer {customer_id: 'CUST0199'})<-[:OWNED_BY]-(p:Policy)-[:ISSUED_AS]->(pr:Product)
OPTIONAL MATCH (p)-[:HAS_CLAIM]->(cl:Claim)
RETURN c.first_name, p.policy_id, pr.product_name, cl.claim_id, cl.claim_status;

// Policyholder and insured are different people
MATCH (holder:Customer)<-[:OWNED_BY]-(p:Policy)-[:COVERS]->(insured:Customer)
WHERE holder <> insured
RETURN count(p) AS policies_with_separate_insured;

// Allocations are exact integers: every policy sums to 10000 bp (expect one row: 10000, 430)
MATCH (p:Policy)-[:DESIGNATES]->(b:Beneficiary)
WITH p, sum(b.allocation_bp) AS total
RETURN total, count(p) AS policies
ORDER BY total;

// Paid claims in rupees (convert units only for display)
MATCH (cl:Claim {claim_status: 'PAID'})
RETURN count(cl) AS paid_claims, sum(cl.paid_amount_minor) / 100.0 AS total_paid_inr;
```
