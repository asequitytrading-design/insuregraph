# InsureGraph — Claude Code Handover Specification

**Project type:** Guided enterprise-style learning project  
**Domain:** Fictional life, disability and critical illness insurance  
**Primary graph store:** Neo4j  
**Semantic modelling:** Protégé / OWL / HermiT  
**RDF validation:** RDFLib + pySHACL  
**Application language:** Python  
**Future retrieval:** Vector RAG + GraphRAG  
**Dataset:** 350 synthetic customers plus related entities  
**Amended:** 2026-12-06 — structured + unstructured knowledge graph (see §6a and §8, M7–M14)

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
- policy documents and clauses;
- product brochures, terms and conditions, exclusions and coverage clauses;
- claim assessment guidelines and medical/disability definitions.

InsureGraph integrates **structured** data (CSV records of customers, policies, products,
claims, beneficiaries) with **unstructured** data (synthetic insurance documents) in one
knowledge graph. It is not a CSV-to-Neo4j exercise. See §6a.

The future assistant may answer questions such as:
- Which policies are held by a customer?
- Who is insured under a policy?
- Which product is associated with a policy?
- Which claims were made under a policy and what is their status?
- Which beneficiaries are designated and what are their allocations?
- Which policy clauses describe a particular coverage or exclusion?
- What evidence supports an answer?
- Which disability definition applies to a given policy, according to the wording version in force at its issue date?
- Which exclusions or waiting periods apply to a policy's product, and where is that stated?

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

### Completed in Claude Code sessions (2026-12-06)
- **M0** dataset reconnaissance: profiler and quality report (PR #1).
- **Dataset v1.1.0**: deterministic, logged corrections per ADR-0001 (PR #2).
- **M1a** strict typed domain models and contract-validating readers (PR #3).
- GitHub repository with protected `main`/`dev`; all changes merge by PR into `dev`.
- Lab 02 ontology imported to `ontology/`; rest of Lab 02 archived in `labs/lab02/`.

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

## 6a. Structured + unstructured knowledge graph (amendment)

### Two kinds of source data

| | Structured | Unstructured |
|---|---|---|
| Examples | Customers, policies, products, claims, beneficiaries | Policy wording, product brochures, terms & conditions, exclusions, claim guidelines, disability definitions |
| Source formats | CSV (later: databases, enterprise systems) | PDF, DOCX, HTML |
| Identity | Business keys (`POL00001`) | Document ID + version + section/clause ID + page |
| Typical question | "Who is insured under POL00001?" | "What does own-occupation disability mean?" |

The value of the knowledge graph comes from **connecting the two**: a structured policy points
to its product, the product version in force at issue date is governed by a specific document
version, and that document's clauses define the concepts that apply.

```mermaid
flowchart LR
  C[Customer CUST0001]:::s -->|OWNS| P[Policy POL00001]:::s
  P -->|ISSUED_AS| PR[Product PR_DIS_OWN]:::s
  PR -->|GOVERNED_BY<br/>effective at issue_date| D[Policy wording v2]:::u
  D -->|HAS_SECTION| S[Section 4 Definitions]:::u
  S -->|CONTAINS_CLAUSE| CL[Clause 4.2 Own occupation]:::u
  CL -->|DEFINES| DD[OwnOccupation<br/>ontology concept]:::o
  CL -->|HAS_CHUNK| CH[Chunk + embedding]:::u
  classDef s fill:#dbeafe,stroke:#1e40af
  classDef u fill:#fef3c7,stroke:#92400e
  classDef o fill:#dcfce7,stroke:#166534
```

Relationship names above are illustrative; final names are decided in M2/M12 and recorded in
`docs/ONTOLOGY_MAPPING.md`.

### Document engineering pipeline

```mermaid
flowchart TD
  SRC[Authored synthetic source<br/>clause IDs = ground truth] --> REN[Render: PDF / DOCX / HTML]
  REN --> PARSE[Parse: text, tables, sections, pages, metadata]
  PARSE --> NORM[Normalised document model<br/>doc_id, version, effective dates, section, clause, page]
  NORM --> CHUNK[Chunking with provenance]
  CHUNK --> EMB[Embeddings -> vector index]
  NORM --> EXT[Entity + relation extraction]
  EXT --> ER[Entity resolution against ontology + Neo4j entities]
  ER --> LINK[Semantic links in Neo4j]
  EMB --> HYB[Hybrid GraphRAG retrieval]
  LINK --> HYB
```

### Requirements

The implementation must eventually support:

1. Document ingestion from PDF, DOCX and HTML.
2. Text **and table** extraction with document metadata.
3. Document **versioning** (with effective dates) and **provenance**: every chunk, clause and
   extracted fact traces to document ID, version, section/clause and page.
4. Semantic chunking and embedding generation.
5. Entity **and relationship** extraction from document content.
6. Entity resolution against ontology concepts and existing Neo4j entities, with confidence and
   explicit handling of ambiguity (no silent best guess).
7. Linking chunks and clauses to policies, products, provisions and ontology concepts.
8. Hybrid retrieval combining vector search and graph traversal.
9. Evidence-grounded answers with document **and section** citations; abstain when evidence is
   missing.

### Design principles

- **Ground truth by construction.** Author the synthetic corpus as structured source (with
  stable clause IDs, versions, cross-references) and *render* it to PDF/DOCX/HTML. Parsing,
  extraction and retrieval can then be scored against known answers.
- **Version-aware linking.** A policy's applicable wording is the product's document version
  in force at the policy `issue_date`. This needs product/document effective dates, which the
  current CSVs do not have — introduce them deliberately (data contract change + ADR), not
  implicitly.
- **Separate document structure from domain semantics.** Document/section/clause/chunk are
  information-artifact concepts; `OwnOccupation`, `Rider`, `PolicyProvision` are domain
  concepts. Prefer reusing W3C PROV-O for provenance over inventing provenance terms. Extend
  the domain ontology only with backup and learner approval.
- **Structured foundation first.** Milestones 0–6 build and verify the structured graph and a
  Cypher query pack. Document ingestion and semantic linking (M7–M12) must be complete before
  the final hybrid GraphRAG (M13).
- **Measure before improving.** The baseline vector RAG and the evaluation harness are built
  *before* graph enhancement, and both systems are compared on the same golden set.
- **Local-first, configurable models.** Embedding, extraction and generation models are
  configurable; a local option (e.g. Ollama) is preferred. Paid APIs or sending data externally
  require learner approval.

### Out of scope for the core path (optional stretch)

- Customer correspondence and claim narratives (per-claim unstructured text). Valuable for
  entity linking to `Claim` records, but adds PII-handling patterns; revisit after M14.
- OCR of scanned documents.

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
| Document rendering (corpus) | Decide in M7 (e.g. python-docx, an HTML→PDF renderer) | Needed only to produce realistic multi-format inputs |
| Document parsing | Decide in M8 (e.g. pypdf/pdfplumber, python-docx, an HTML parser; compare with Docling) | Prefer small, inspectable libraries; justify any heavy framework |
| Vector index | Decide in M9 (Neo4j native vector index vs separate store) | Neo4j vector index keeps vectors next to graph entities |
| Extraction | Decide in M11 (rules + dictionary from ontology labels vs local LLM) | Start explainable; measure precision/recall on gold labels |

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
- identify mismatches and unresolved modelling questions;
- record which document/provenance concepts (Document, Section, Clause, Chunk, version, effective dates) the ontology lacks — gap analysis only, no extension yet.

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

### Milestone 6 — Structured graph exploration and query pack
Tasks:
- customer 360, policy 360, claim traceability, beneficiary allocations, product exploration;
- answer golden questions GQ-001…GQ-014 from the graph alone, with expected results;
- explain query plans only when useful.

Acceptance:
- query pack with expected results — the verified **structured-graph foundation**;
- learner can explain MATCH, OPTIONAL MATCH, WITH, aggregation and variable-length traversal as used.

### Milestone 7 — Synthetic document corpus (multi-format, versioned)
Tasks:
- author fictional policy wording, product brochures, terms & exclusions, claim guidelines and
  disability definitions for the six products;
- include at least two versions of some documents with effective dates, cross-references,
  tables (e.g. benefit schedules) and deliberately similar-but-different clauses;
- render to PDF, DOCX and HTML; keep the authored source as ground truth (clause IDs);
- add product/document effective-date data needed for version-aware linking (contract change + ADR).

Acceptance:
- corpus clearly synthetic; every clause has a stable ID, version and section;
- gold annotations exist for clause→concept and clause→product links;
- learner approves any new rendering dependency.

### Milestone 8 — Document ingestion and parsing
Tasks:
- parse PDF, DOCX and HTML into one normalised document model (text, tables, headings/sections,
  page numbers, metadata, version, checksum);
- load Document / Section / Clause structure into Neo4j idempotently with provenance.

Acceptance:
- parsed structure matches the authored source (section/clause recall reported per format);
- tables extracted as tables, not flattened text;
- re-ingesting the same version creates no duplicates; a new version is a new node.

### Milestone 9 — Chunking, embeddings and vector index
Tasks:
- chunk along document structure (clause/section aware) with size limits;
- attach provenance (doc, version, section, clause, page) to each chunk;
- generate embeddings with a configurable model; build a vector index.

Acceptance:
- every chunk traces to its source location; chunk statistics reported;
- deterministic chunk IDs; re-runs are idempotent;
- embedding model choice and data-transfer implications approved by learner.

### Milestone 10 — Baseline vector RAG and evaluation harness
Tasks:
- retrieval (top-k), context assembly and grounded answer generation with citations;
- evaluation harness: retrieval metrics (precision@k, recall@k, MRR) against gold evidence,
  answer correctness, faithfulness, citation correctness, abstention, latency and cost.

Acceptance:
- baseline runs on the full golden set; results stored as a reproducible report;
- unsupported questions are abstained on, not answered from model memory.

### Milestone 11 — Entity and relationship extraction, entity resolution
Tasks:
- extract domain entities (products, conditions, benefits, waiting periods, exclusions,
  definitions) and relations (DEFINES, EXCLUDES, APPLIES_TO, REFERS_TO …) from clauses;
- resolve mentions to ontology concepts and existing Neo4j entities with confidence scores;
- route ambiguous or low-confidence matches to an explicit review list.

Acceptance:
- extraction precision/recall measured against gold annotations;
- no silent best-guess resolution; ambiguity is visible.

### Milestone 12 — Semantic linking into the knowledge graph
Tasks:
- link clauses/chunks to products, provisions, policies (via version in force at issue date)
  and ontology concepts in Neo4j;
- decide and document any ontology extension (document vs domain concepts; PROV-O reuse);
- extend SHACL/validation to the new link types where appropriate.

Acceptance:
- `docs/ONTOLOGY_MAPPING.md` covers document and link concepts;
- sample traversal Customer → Policy → Product → Document version → Clause → Concept works;
- ontology changes backed up and approved.

### Milestone 13 — Hybrid GraphRAG
Tasks:
- query-time entity resolution; graph neighbourhood and version-aware traversal;
- combine graph evidence with vector-retrieved chunks; assemble cited context.

Acceptance:
- same golden set and harness as M10;
- evidence paths and source chunks visible for every answer.

### Milestone 14 — Comparison, evaluation and hardening
Tasks:
- compare baseline vs hybrid per question category; analyse regressions;
- authorization before retrieval, temporal status handling, error handling, logging,
  configuration and security review.

Acceptance:
- repeatable comparison report with improvements and regressions documented;
- limitations and failure cases documented; no production-readiness claims.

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

16. Which disability definition applies to policy X (a PR_DIS_OWN policy), per the wording in force at its issue date? *(hybrid: graph + version-aware document)*
17. What waiting period applies to policy Y, and which clause states it? *(hybrid)*
18. Which exclusions in the critical-illness wording changed between versions 1 and 2? *(document versions)*
19. A question whose answer is not in any source — the system must abstain. *(negative)*
20. A question about a policy the user is not authorised to see — retrieval must not return it. *(access control)*

For questions 1–14, answers should be grounded in structured graph facts. Question 15 requires
the synthetic document corpus and citations. Questions 16–18 require **both** structured graph
facts and document evidence, and are the main test of hybrid GraphRAG. Questions 19–20 test
abstention and authorization. Concrete IDs for 16–20 are fixed in M7 when the corpus exists.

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

## 12. Current position and next task

M0 and dataset v1.1.0 are merged; M1a is in review (PR #3). Next: **M1b** — configuration,
logging and the `insuregraph` CLI. Then continue with M2 in order. Do not start document work
(M7+) before the structured foundation (M0–M6) is verified.
