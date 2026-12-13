# Architecture Overview

## Why this project is layered

An insurance knowledge assistant needs more than a graph database. It needs trusted source data, explicit domain meaning, validation, graph relationships, document evidence and measurable retrieval quality.

```mermaid
flowchart LR
  CSV[CSV source data] --> DQ[Data quality]
  OWL[OWL ontology] --> RDF[RDF data graph]
  CSV --> RDF
  SHACL[SHACL shapes] --> VALID[pySHACL]
  RDF --> VALID
  DQ --> NEO[Neo4j]
  VALID -->|conforms| NEO
  DOC[Policy documents] --> CHUNK[Chunk and metadata]
  CHUNK --> VEC[Vector retrieval]
  NEO --> GRAPH[Graph retrieval]
  VEC --> CTX[Evidence context]
  GRAPH --> CTX
  CTX --> LLM[LLM]
  LLM --> EVAL[Evaluation]
```

## OWL, SHACL and Neo4j have different jobs

- **OWL:** formal vocabulary and logical semantics. A reasoner can derive consequences from axioms under OWL's open-world assumptions.
- **SHACL:** checks whether a particular RDF data graph satisfies declared shapes. It is suited to required fields, datatype checks, cardinality and value constraints.
- **Neo4j:** stores and traverses operational property-graph data. It supports graph queries and application access.
- **Python:** orchestrates data reading, validation, mapping, ingestion and evaluation.
- **RAG/GraphRAG:** retrieves evidence from documents and graph relationships to support answers. The hybrid pipeline (entity resolution, graph facts with paths, version-scoped retrieval) is described in [`GRAPHRAG.md`](GRAPHRAG.md).

These technologies complement each other; none replaces all the others.

## Data flow

1. Read CSVs and validate their schemas and references.
2. Map records to RDF terms using the inspected ontology namespace.
3. Validate RDF data with SHACL.
4. Load accepted records into Neo4j using an explicit mapping.
5. Parse synthetic policy documents and preserve provenance.
6. Build vector and graph retrieval.
7. Assemble evidence and generate answers: entities → access-checked graph facts (M14b) →
   version-scoped clauses → local model (`GRAPHRAG.md`).
8. Evaluate against a fixed golden question set: per category, regressions, repeatability and
   learner review (`EVALUATION.md` §6), with a security review (`SECURITY_REVIEW.md`).

## Architectural decision: why validate RDF before Neo4j?

The learning objective is to understand semantic-web validation explicitly. SHACL works over RDF graphs. A CSV-to-RDF mapping creates a transparent boundary where OWL terms and SHACL shapes can be applied. Neo4j remains the operational graph store. Later, investigate Neo4j neosemantics (n10s) or another mapping strategy, but do not make that an initial dependency.

## Key modelling question

The initial property graph has Customer nodes with `OWNED_BY` and `COVERS` relationships. The ontology models Policyholder and Insured as role concepts. The implementation must document whether those roles are:
- relationship types to a Person/Customer;
- explicit participation/role nodes;
- or reified policy-party relationships with role attributes.

For the first iteration, preserve the simple known graph pattern while making the role semantics explicit in the mapping documentation. Do not silently assert that policyholder and insured are always the same person.
