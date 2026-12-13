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

## 6. M8b — the document graph

`insuregraph neo4j load-docs [--dry-run]` and `insuregraph neo4j verify-docs` (read-only) load the
parsed corpus into the same `insuregraph` database, next to the structured graph.

```mermaid
graph LR
  D((Document)) -- HAS_VERSION --> V((DocumentVersion<br/>PW-DIS-OWN@2))
  V -- HAS_SECTION --> S((Section))
  S -- CONTAINS_CLAUSE --> C((Clause))
  C -- HAS_TABLE --> T((Table))
  C -- "SUPERSEDES {text_changed}" --> C1((Clause in v1))
  V -- HAS_RENDITION --> R((Rendition pdf/docx/html))
  V -- APPLIES_TO --> P((Product))
  POL((Policy)) -- ISSUED_AS --> P
```

| Rule | Why |
|---|---|
| Key per version (`doc@version`); clause key `doc@version#clause_id` | Clause text differs per version; a new version is a new node, and a re-load is a no-op |
| **Versions are immutable** | If a loaded version's source checksum changes, the load is refused: bump the version |
| **The PDF parse is canonical**; DOCX and HTML must agree with it | It is what production ingests, and it has pages. A cross-format check needs no ground truth. |
| `SUPERSEDES {text_changed}` between versions | A version diff becomes a graph query (GQ-018) |
| Tables are `Table` nodes with `rows_json` | Tables stay tables; Neo4j properties cannot hold a list of lists |
| **Gold annotations are never loaded** | They are the answer key for M12 extraction and for evaluation |
| Policy → wording is a query: `APPLIES_TO` + issue date within effective dates | Direct `GOVERNED_BY` edges are derived in M12 (ADR-0002) |

The guard and `neo4j verify` were updated, because one database now holds two graphs. The guard
accepts document labels, and the structured `total_nodes` check counts only structured labels.

### Live results (2026-12-12)

| Run | Nodes | Relationships | Constraints | Verification |
|---|---:|---:|---:|---|
| 1 | 258 | 297 | 6 | PASS: 16 counts + 5 version-aware policy checks |
| 2 | 0 | 0 | 0 | PASS |

The structured graph still reconciles (1,533 nodes, 19/19 integrity checks), and the M6 query
pack still matches 21/21. The version-aware query resolves every gold policy to its gold
wording version: POL00333 to `PW-DIS-OWN@1`, POL00199 to `@2`, POL00255 to `@1`, POL00036 to
`PW-DIS-ANY@1`, and POL00242 to `PW-CI-PLUS@2`.

**Found while building it:** the cross-format check refused the first load. The PDF table cells
still contained their line wraps ("…two\nlimbs"), and the M8a scorer had hidden this, because
it collapsed whitespace before comparing cells. The fix was to rejoin wrapped cell lines in the
PDF reader **and** compare cells strictly in the scorer. With the old reader, the strict scorer
reports PDF table recall of 60%.

### Try it (`:use insuregraph`)

```cypher
// GQ-016: the disability definition in force for a policy, with page provenance
MATCH (p:Policy {policy_id: 'POL00333'})-[:ISSUED_AS]->(:Product)
      <-[:APPLIES_TO]-(v:DocumentVersion {doc_type: 'policy_wording'})
WHERE v.effective_from <= p.issue_date
  AND (v.effective_to IS NULL OR p.issue_date <= v.effective_to)
MATCH (v)-[:HAS_SECTION]->(:Section)-[:CONTAINS_CLAUSE]->(c:Clause {number: '2.1'})
RETURN p.issue_date, v.key, c.clause_id, c.page_start, c.text;
// → 2017-02-17, PW-DIS-OWN@1, PW-DIS-OWN-2.1, page 1, "…and are not working in any occupation…"

// GQ-018: critical-illness exclusions changed or added from v1 to v2
MATCH (:DocumentVersion {key: 'PW-CI-PLUS@2'})-[:HAS_SECTION]->(:Section {number: 5})
      -[:CONTAINS_CLAUSE]->(c:Clause)
OPTIONAL MATCH (c)-[s:SUPERSEDES]->(old:Clause)
WITH c, s, old WHERE old IS NULL OR s.text_changed
RETURN c.clause_id, c.title, CASE WHEN old IS NULL THEN 'added in v2' ELSE 'changed' END;
// → 5.2 changed, 5.4 changed, 5.5 added in v2
```

## 7. M12 — links between the graphs

M12 joins the structured graph, the document graph and the ontology. All links are derived
offline from files in the repository, loaded idempotently, and re-derivable: a reload removes
links that the current derivation no longer produces.

```mermaid
graph LR
  C((Customer)) -- COVERS --- P((Policy))
  P -- ISSUED_AS --> PR((Product))
  P -- "GOVERNED_BY {derived_from: catalog}" --> V((DocumentVersion))
  V -- APPLIES_TO --> PR
  V -- HAS_SECTION --> S((Section)) -- CONTAINS_CLAUSE --> CL((Clause))
  CL -- "DEFINES / EXCLUDES / MENTIONS {run_id, methods, confidence}" --> K((Concept))
  CL -- "APPLIES_TO {run_id}" --> PR
  K -- SUBCLASS_OF --> K2((Concept))
  X((ExtractionRun))
```

| Step | Command | What it writes | Source |
|---|---|---|---|
| 12b | `neo4j link-policies [--dry-run]` | 430 `GOVERNED_BY` (one per policy) | Catalog effective dates + `policies.csv` (ADR-0002); never a model |
| 12c | `neo4j link-concepts [--dry-run]` | 56 `Concept`, 44 `SUBCLASS_OF`, 1 `ExtractionRun`, 120 concept links, 180 clause `APPLIES_TO` | Ontology 1.2.0 + the M11 resolution of `build/extraction/{llm,rules}.json` |
| 12d | `neo4j golden-links` | nothing (read-only) | The link pack, `queries/links/` |

Read-only checks: `neo4j verify-policy-links`, `neo4j verify-concept-links`.

| Rule | Why |
|---|---|
| `GOVERNED_BY` only to **policy wordings** | The wording is the contract; brochures, shared definitions and the claims guide stay reachable through `APPLIES_TO` with their own dates |
| Derivation fails on a gap or overlap | ADR-0002 coverage rule: exactly one wording per issue date, or no link at all |
| Concepts come from the **ontology**, not the extraction | All 56 domain classes and their hierarchy, so a query can roll up to `Hazard`, not only `Suicide` |
| Only **accepted** links (both extractors agree) | Learner decision 3a; the 197 review items stay in the file |
| Every link carries `run_id`, `methods`, `confidence` | PROV-O pattern (ontology 1.2.0); the run ID is a hash of the extraction inputs |
| A link with no IRI is refused | Nothing real to point at (M2 rule: no invented IRIs) |

### Live results (2026-12-13)

| Step | First run | Second run | Verification |
|---|---|---|---|
| `link-policies` | 430 created | 0 created, 0 removed | PASS: 6 checks incl. agreement with the M8b in-force query, 5 gold policies |
| `link-concepts` | 57 nodes, 344 relationships | 0, 0 | PASS: 8 counts, 5 acceptance traversals (21, 24, 11, 21, 21 rows) |
| `golden-links` | — | — | 6/6 cases match |

**The acceptance traversal works:** Customer → Policy → Product → DocumentVersion → Clause →
Concept (`queries/links/LX-001.cypher`). For `POL00333` (insured `CUST0350`, issued under
`PW-DIS-OWN@1`) it returns 21 links, e.g. `PW-DIS-OWN-2.1 DEFINES OwnOccupation`,
`5.1 EXCLUDES SelfInjury` (root `Hazard`), `5.2 EXCLUDES PreExistingCondition` (root
`MedicalCondition`).

**What M10 could not answer:** "Which disability definition applies to POL00333?"
(`LX-002`): **OwnOccupation**, from the v1 wording in force at its issue date; `POL00036`:
**AnyOccupation**. The M10 baseline refused this (GQ-017): the documents alone do not say
which version applies.

**Caveat for M13: the concept links are only as good as M11.** Accepted links are about 45%
precise against the gold (`docs/EXTRACTION.md` §5). `EXCLUDES` is the most reliable (both
extractors had recall 1.0); many `MENTIONS` are common words such as `Insured`, which the gold
guideline would not link. Treat `MENTIONS` as a retrieval hint, not a fact. `GOVERNED_BY` is
exact: it is derived, not extracted.
