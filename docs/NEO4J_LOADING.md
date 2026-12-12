# Neo4j Loading

Milestone 5. Loads the validated dataset into Neo4j as the operational property graph.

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
