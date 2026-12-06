# InsureGraph — Claude Code Handover Specification

**Project type:** Guided enterprise-style learning project  
**Domain:** Fictional life, disability and critical illness insurance  
**Primary graph store:** Neo4j  
**Semantic modelling:** Protégé / OWL / HermiT  
**RDF validation:** RDFLib + pySHACL  
**Application language:** Python  
**Future retrieval:** Vector RAG + GraphRAG  
**Dataset:** 350 synthetic customers plus related entities

---

## 1. Mission

Build InsureGraph incrementally as a documented, reproducible learning project. The objective is to understand the full path from domain modelling to data validation, graph construction, retrieval and evaluation.

This is not a production insurance decision engine. It must not determine claim eligibility, approve claims or provide legal/financial advice.

## 2. Learner profile and teaching expectations

The learner is an experienced engineering manager with strong data engineering and distributed-systems background, currently deepening practical AI/ML, knowledge graph and agentic AI skills.

Claude should:
- teach ontology/RDF/SHACL/Neo4j/GraphRAG concepts from first principles;
- connect each concept to familiar data engineering and platform patterns;
- explain why a design is chosen and what alternatives exist;
- show architecture/data-flow diagrams;
- explain code module by module;
- provide exact terminal commands and expected outputs;
- pause at checkpoints so the learner can run commands and share screenshots/logs;
- avoid skipping ahead or assuming successful execution.

Do not assume the learner wants Claude to implement everything autonomously. The desired mode is **pair-programming tutor**.

## 3. Business scenario

InsureGraph is a fictional insurer's knowledge intelligence platform. It will help users explore relationships among:
- customers;
- policyholders and insured persons;
- insurance products;
- policies;
- policy provisions and riders;
- beneficiaries;
- claims;
- disability definitions (own occupation / any occupation);
- policy documents and clauses.

The future assistant may answer questions such as:
- Which policies are held by a customer?
- Who is insured under a policy?
- Which product is associated with a policy?
- Which claims were made under a policy and what is their status?
- Which beneficiaries are designated and what are their allocations?
- Which policy clauses describe a particular coverage or exclusion?
- What evidence supports an answer?

The assistant must distinguish data facts from interpretation and must cite source records/documents.

## 4. Current known state

### Completed manually
- Neo4j Desktop installed and a local database created.
- Neo4j Browser accessed.
- A small initial graph was loaded and explored: 20 nodes and 22 relationships.
- User has queried policy/customer relationships using Cypher.
- Protégé installed and the corrected InsureGraph OWL ontology opened.
- HermiT selected and successfully classified the ontology. Protégé log reported processing in 88 ms.
- User switched between Asserted and Inferred class hierarchy views. The visible class hierarchy was the same, which is an acceptable result for the current axioms.
- Next learning topic is SHACL.

### Existing ontology
The corrected ontology file was created in a previous working session and is not bundled in this handover because the actual file was not available in the current packaging runtime. The learner must copy the validated files into:
- `ontology/insuregraph.owl`
- optionally `ontology/insuregraph.owl.ttl`

**Claude must inspect the actual file before generating namespace-dependent RDF or claiming that its classes/properties match.** Do not reconstruct a different ontology from this specification.

### Initial graph pattern already explored
- `(:Policy)-[:OWNED_BY]->(:Customer)` — policyholder
- `(:Policy)-[:COVERS]->(:Customer)` — insured
- `(:Policy)-[:ISSUED_AS]->(:Product)`
- `(:Policy)-[:HAS_CLAIM]->(:Claim)`
- `(:Policy)-[:DESIGNATES]->(:Beneficiary)`

The first graph was deliberately simple. The future design must explicitly address the beneficiary's associated customer and the fact that policyholder and insured may be different people.

## 5. Dataset specification

### Included data
`data/raw/` contains:
- `customers.csv` — exactly 350 customers
- `products.csv` — 6 products
- `policies.csv` — 430 policies
- `claims.csv` — generated claims linked to policies
- `beneficiaries.csv` — one or two beneficiaries per policy

`data/reference/taxonomy.csv` contains a small taxonomy reference aligned with the learning domain.

All data is synthetic. Use `example.test` email domain and synthetic telephone placeholders. Do not interpret any row as a real person.

### Data contract

| File | Primary key | Important fields |
|---|---|---|
| customers.csv | customer_id | names, DOB, email, phone, city/state, occupation, annual income, status, marketing consent |
| products.csv | product_id | product name/type/description |
| policies.csv | policy_id | status, issue date, face amount, premium, product ID, policyholder customer ID, insured customer ID, currency |
| claims.csv | claim_id | policy ID, claim type/status, submitted date, requested amount, paid amount, currency |
| beneficiaries.csv | beneficiary_id | policy ID, customer ID, beneficiary name, relationship, allocation percentage |

Read `data/DATASET_PROFILE.json` for exact counts and generation metadata.

### Integrity expectations
The initial reconnaissance must verify:
- 350 customer rows and unique customer IDs;
- unique product, policy, claim and beneficiary IDs;
- every policy's product and customer references resolve;
- every claim's policy reference resolves;
- every beneficiary's policy and customer references resolve;
- beneficiary allocations sum to 100% per policy within a documented decimal tolerance;
- dates parse as ISO dates;
- monetary values are non-negative decimals;
- `paid_amount` does not exceed `requested_amount`;
- all status/type values belong to declared vocabularies.

Do not “fix” data automatically during reconnaissance. Report issues first.

## 6. Target architecture

```mermaid
flowchart TD
    A[CSV synthetic source data] --> B[Python ingestion and profiling]
    B --> C[Data contract checks]
    C --> D[RDF data graph]
    E[OWL ontology from Protégé] --> D
    F[SHACL shapes] --> G[pySHACL validation]
    D --> G
    G -->|Conforms| H[Neo4j graph loading]
    H --> I[Cypher graph queries]
    J[Policy documents / clauses] --> K[Document parsing and chunking]
    K --> L[Entity and clause linking]
    H --> M[Graph retrieval]
    L --> N[Vector index]
    M --> O[Context assembly]
    N --> O
    O --> P[LLM answer generation with evidence]
    P --> Q[Evaluation and observability]
```

The diagram is a target-state concept, not a claim that all connectors already exist. In particular, RDF validation and Neo4j loading require an explicit mapping boundary.

### Architectural layers

1. **Source layer:** CSVs and later synthetic policy documents.
2. **Data quality layer:** schema, type, referential and domain checks.
3. **Semantic layer:** OWL ontology, controlled vocabulary and mappings.
4. **Validation layer:** RDF data graph and SHACL shapes.
5. **Knowledge graph layer:** Neo4j nodes, relationships, constraints and indexes.
6. **Retrieval layer:** vector retrieval, graph traversal and context assembly.
7. **Generation layer:** LLM with grounded prompts and citations.
8. **Evaluation layer:** golden questions, retrieval metrics, answer quality, latency and cost.

## 7. Technology choices and rationale

Start small; do not add infrastructure without need.

| Concern | Initial choice | Rationale |
|---|---|---|
| Language | Python 3.11+ | Mature RDF, Neo4j and AI ecosystem |
| RDF graph | RDFLib | Explicit, inspectable RDF graph construction |
| SHACL | pySHACL | Local, scriptable SHACL validation |
| Graph DB | Existing local Neo4j | Reuse learner's installed environment |
| Neo4j client | Official Python driver | Parameterized Cypher and transactions |
| Tests | pytest | Repeatable validation and regression tests |
| Quality | ruff | Formatting/linting with low setup overhead |
| Configuration | environment variables / python-dotenv | Keep secrets out of source |
| RAG baseline | Choose only after graph stage | Avoid premature framework complexity |
| LLM provider | Configurable, learner-approved | Avoid hard dependency or unapproved external data transfer |

Do not introduce LangChain/LlamaIndex/vector database/agent framework until a clear milestone requires it. Explain the trade-off before recommending.

## 8. Milestones and acceptance criteria

### Milestone 0 — Repository and dataset reconnaissance
Tasks:
- inspect tree, CSV headers and row counts;
- generate null/duplicate/type/domain checks;
- validate foreign keys and beneficiary allocation totals;
- create `reports/dataset_quality_report.md` and machine-readable summary.

Acceptance:
- 350 customers confirmed;
- every CSV profiled;
- referential integrity and allocation totals reported;
- no source data changed;
- learner understands the data contract.

### Milestone 1 — Python project foundation
Tasks:
- create packaging, config, logging, CLI entry point;
- define typed data models and CSV readers;
- add tests for schema and parsing.

Acceptance:
- `pip install -e ".[dev]"` works;
- CLI help works;
- tests pass;
- no credentials in repository.

### Milestone 2 — OWL ontology inspection and mapping
Tasks:
- inspect actual OWL classes, object properties, data properties, domain/range, inverse properties, restrictions and annotations;
- extract ontology IRI and namespace;
- map CSV fields and graph relationships to ontology terms;
- identify mismatches and unresolved modelling questions.

Acceptance:
- `docs/ONTOLOGY_MAPPING.md` completed;
- no invented class/property IRIs;
- role modelling and beneficiary mapping documented;
- learner understands OWL vs database schema.

### Milestone 3 — RDF graph construction
Tasks:
- create RDF data graph from validated CSVs;
- use actual ontology namespace;
- represent identifiers, dates, decimals and booleans with correct datatypes;
- keep source identifiers and provenance.

Acceptance:
- deterministic RDF serialization;
- triple counts reported;
- sample customer-policy-claim traversal inspectable;
- tests for datatype and link integrity.

### Milestone 4 — SHACL validation
Tasks:
- author separate shapes graph;
- start with Policy shape and expand to Customer, Claim and Beneficiary;
- test valid and deliberately invalid RDF fixtures;
- generate human-readable and machine-readable reports.

Acceptance:
- valid graph conforms;
- invalid graph fails for expected reasons;
- tests assert report status and focus nodes/paths;
- learner can explain SHACL target, path, cardinality, datatype and severity.

### Milestone 5 — Neo4j ingestion
Tasks:
- configure local Neo4j connection safely;
- create uniqueness constraints;
- load products/customers/policies/beneficiaries/claims idempotently;
- use batches and parameterized Cypher;
- preserve relationship direction and role semantics.

Acceptance:
- repeat run creates no duplicates;
- node/relationship counts reconcile to CSV;
- orphan checks pass;
- sample Cypher queries return expected records;
- no destructive database operations.

### Milestone 6 — Graph exploration and semantic queries
Tasks:
- customer 360;
- policy 360;
- claim traceability;
- beneficiary allocations;
- product and coverage exploration;
- explain query plans only when useful.

Acceptance:
- query pack with expected results;
- learner can explain MATCH, OPTIONAL MATCH, WITH, aggregation and variable-length traversal as used.

### Milestone 7 — Synthetic document corpus and entity linking
Tasks:
- create fictional policy wording, product brochures and claim procedure documents;
- preserve document ID, version, section and page/paragraph provenance;
- chunk and link terms to ontology/graph entities.

Acceptance:
- document corpus clearly synthetic;
- chunks trace to source sections;
- entity-linking confidence and ambiguity handled explicitly.

### Milestone 8 — Baseline RAG
Tasks:
- implement chunking, embeddings, retrieval and grounded answer generation;
- keep model/embedding provider configurable;
- include evidence citations.

Acceptance:
- baseline runs on golden questions;
- no answer without evidence for unsupported facts;
- retrieval and generation evaluated separately.

### Milestone 9 — GraphRAG
Tasks:
- add entity resolution and graph neighborhood retrieval;
- combine vector and graph evidence;
- compare baseline RAG with GraphRAG.

Acceptance:
- same golden question set used for comparison;
- retrieval improvements and regressions documented;
- evidence paths and source chunks visible.

### Milestone 10 — Evaluation and hardening
Tasks:
- retrieval metrics (precision@k, recall@k, MRR where labels exist);
- answer correctness and faithfulness rubric;
- latency/cost tracking;
- error handling, logging, configuration and security review.

Acceptance:
- repeatable evaluation report;
- limitations and failure cases documented;
- no production readiness claims.

## 9. Golden question starter set

Use these as initial graph/RAG test questions. Expand them with expected entities, expected relationships and evidence requirements.

1. Which policies are owned by customer CUST0001?
2. Who is insured under policy POL00001?
3. Which product is associated with policy POL00001?
4. Which claims were submitted under policy POL00001?
5. What is the status and requested amount of each claim under policy POL00001?
6. Who are the beneficiaries of policy POL00001?
7. Do beneficiary allocations for policy POL00001 sum to 100%?
8. Find active policies for a customer in Bengaluru.
9. Which customers are policyholders on more than one policy?
10. Which policies have a different policyholder and insured person?
11. Which claims are still under review?
12. Which product types are represented in the policy portfolio?
13. Which policies have no claims?
14. Which customer records have no policy relationship?
15. What evidence in the policy wording describes own-occupation disability?

For questions 1–14, answers should be grounded in structured graph facts. Question 15 requires the future synthetic document corpus and citations.

## 10. Non-functional requirements

- Reproducible setup on macOS.
- Deterministic data and tests.
- Idempotent ingestion.
- Clear error messages and logs.
- No secrets or real personal data.
- Modular code with tests.
- No unapproved paid services.
- No destructive database operations without explicit approval.
- Clear separation of ontology semantics, validation constraints and application logic.

## 11. Definition of done for each milestone

A milestone is complete only when:
1. code exists and is explained;
2. tests pass;
3. commands and expected output are documented;
4. learner has run the step successfully;
5. architecture/data flow is documented;
6. known limitations are recorded;
7. learner explicitly agrees to proceed.

## 12. Claude's first task

Begin with Milestone 0 only. Inspect the dataset, produce a quality report, explain every check, and pause. Do not build the Python ingestion pipeline, SHACL shapes, Neo4j loader or RAG components until the learner has reviewed the findings.
