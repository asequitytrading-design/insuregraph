# Changelog

## 0.1.0 — Learning project bootstrap
- Added guided Claude Code instructions and handover specification.
- Added deterministic synthetic insurance dataset with 350 customers.
- Added architecture, data model and learning roadmap documentation.
- Reserved package modules for ingestion, validation, graph, RAG and evaluation.

## Unreleased — Milestone 14: comparison, evaluation and hardening
- Learner decisions (ADR-0004): customer/staff principals with authorisation before retrieval
  (1a), hybrid v2 as a third system (2a), learner review as the reference (3a), no M11 re-run
  (4a).
- 14a: `rag/systems.py` (one interface per system); `evaluation/comparison.py` +
  `comparison_report.py`; `insuregraph eval compare --repeat N` → `reports/comparison.md` and
  `.json`: inputs fingerprint, repeatability, per-category results, case-by-case changes for
  three pairs, learner review tied to the answer hash (`corpus/gold/answer_review.csv`).
- 14a-2: hybrid-v2: negative-fact and supporting-detail prompt rules, diff facts filtered to
  pinned clauses; `Fact.clauses`.
- 14b: `rag/access.py` (`Principal`, `ACCESS_PREDICATE` in every policy-scoped query, not
  authorised = not found, no default principal); GQ-020 (`corpus/gold/access_questions.json`);
  `evaluation/access.py` leak checker from the CSVs (names count only when no visible customer
  has them); leaks counted as regressions; `rag context --as`.
- 14c: status facts dated to the snapshot (`as of 2026-12-31`); exit code 3 with one line when
  Neo4j or Ollama is unavailable, plus a fail-fast connection check in `open_driver`;
  `rag/request_log.py` (one allow-listed JSON line per request, no question, IDs or names);
  `RAG_K`/`RAG_THRESHOLD`/`RAG_FETCH` settings; `insuregraph rag ask`.
- 14d: `docs/SECURITY_REVIEW.md` (threat model, evidence, open controls), `EVALUATION.md` §6–7,
  `GRAPHRAG.md` §8, ADR-0004.
- Results (2 runs): hybrid-v2 24/24 right outcomes, 0 regressions, 0 leaks, 24/24 stable.
- Tests: 580 → 623.

## Unreleased — Milestone 13: hybrid GraphRAG
- Learner decisions (ADR-0003): graph expectations for entity-anchored structured questions
  (1a), `DEFINES`/`EXCLUDES` pins only behind a relation word (2a), vector fallback without an
  anchor (3a), results recorded without tuning.
- `insuregraph.rag.entities`: rule-based query-time entity resolution, lexicon from the graph.
- `insuregraph.rag.graph_context`: facts with Cypher paths, versions in scope, version diffs;
  `insuregraph rag context [--retrieve]`.
- `insuregraph.rag.hybrid`: version-scoped exact cosine ranking in Neo4j, relation pins,
  baseline fallback; `eval retrieval --system hybrid` → `reports/retrieval_eval_hybrid.md`.
- `insuregraph.rag.hybrid_answer` + hybrid prompt; `golden_set(expectations="graph")`;
  `eval answers --system hybrid [--only]` → `reports/answer_eval_hybrid.md`.
- Clause citation metrics count only clause keys (graph facts `G1…` are not clause evidence).
- Results: abstention accuracy 0.409 → 0.955, retrieval recall@5 0.381 → 0.952, 0 unsupported
  answers, 0 invented citations. `docs/GRAPHRAG.md`.
- Tests: 538 → 580.

## Milestone 12: semantic linking into the knowledge graph (PR #24)
- Learner decisions: ontology 1.2.0 as written (1a), `MENTIONS` guideline documented with gold
  links unchanged (2a), accepted links only (3a), SHACL for links via an RDF export.
- Ontology 1.2.0 (`ontology/changes/v1.2.0-additions.ttl`, 1.1.0 archived): `doc:` document
  module with PROV-O reuse; 34 concepts + 6 grouping classes. The release builder replaces
  `owl:versionInfo`; gold concept names drop `proposed:`; `docs/ONTOLOGY_MAPPING.md` §8.
- `insuregraph.graph.policy_links`: `GOVERNED_BY` from the catalog; `neo4j link-policies`,
  `neo4j verify-policy-links`.
- `insuregraph.graph.concept_links`: concepts, `SUBCLASS_OF`, accepted clause links with run
  provenance; `neo4j link-concepts`, `neo4j verify-concept-links`.
- `insuregraph.rdf.links` + `shacl/insuregraph-link-shapes.ttl`: `rdf links`;
  `reports/link_validation_report.*` (conforms).
- Link pack `queries/links` (LX-001 acceptance traversal, LX-002 definition in force) and
  `neo4j golden-links` (6/6).
- `resolve` and the loaders share one resolution helper; old `proposed:X` names resolve to `X`.
- Fixed the flaky DOCX reproducibility test (`SOURCE_DATE_EPOCH` for pandoc's reference DOCX).
- Tests: 487 → 538.

## Milestone 11: entity/relation extraction and resolution (PR #23)
- Learner decisions: approach C (rules baseline + LLM, same gold), closed 41-concept vocabulary
  with an `other` escape into review, synonyms from names only, results recorded without tuning,
  review ranked with nothing dropped.
- `insuregraph.evaluation.extraction`: gold loader (implicit single-product links), strict and
  any-relation scoring, per relation/concept, products, links on administrative clauses;
  extraction and resolution reports.
- `insuregraph.extraction`: `model` (links, review items, JSON save/load), `clauses` (extractor
  input), `rules` (extractor B), `llm` (extractor A: qwen3.5:9b, schema enums close the
  vocabulary), `resolve` (agreement → accepted with IRIs; ambiguous and low-confidence review;
  proposed concepts get no IRI; ranked review).
- `insuregraph.rag.generate.ollama_chat_json`: the local-only chat call shared by M10 and M11.
- `insuregraph extract --method rules|llm [--limit --out --report]` and
  `insuregraph resolve [--extraction … --out --report]`; `reports/extraction_rules.md`,
  `reports/extraction_llm.md`, `reports/extraction_resolved.md`; `docs/EXTRACTION.md`.
- Results: concepts strict F1 rules 0.442, LLM 0.466, accepted 0.419 (precision 0.450);
  products F1 ≈ 0.98; 197 review items (59 of 75 ambiguous contain the gold answer).
- Tests: 430 → 487.

## Milestone 10: baseline vector RAG and evaluation harness (PR #22)

### M10b: generation and answer metrics
- `insuregraph.rag.generate`: qwen3.5:9b via local Ollama (`LLM_MODEL`, `LLM_PROVIDER=ollama`
  only), temperature 0, fixed seed, JSON-schema output; `parse_generation` testable on its own.
- `insuregraph.rag.baseline`: top-k clauses, abstain below a score threshold without calling the
  model, otherwise generate; the model can abstain too.
- `insuregraph.evaluation.answers`: outcomes, fact recall, citation precision/recall (strict and
  version-blind), invented citations, a lexical faithfulness proxy, tokens and latency.
- `insuregraph eval answers [--k --threshold --llm-model --limit --report]`;
  `reports/answer_eval.md`.
- Baseline, recorded as is: abstention accuracy 0.727; 0 unsupported answers and 0 invented
  citations, but 6 of 7 answerable cases refused (4 retrieval misses, 2 need the graph).
- Tests: 412 → 430.

### M10a: golden set and retrieval evaluation
- `insuregraph.evaluation.goldset`: the full golden set as 22 cases (14 structured, which a
  documents-only system should abstain on; 7 with gold evidence; 1 abstention).
- `insuregraph.evaluation.retrieval`: precision@k, recall@k and MRR, strict
  (version-specific) and version-blind; top-1 score distributions.
- `insuregraph eval retrieval [--report]`; `reports/retrieval_eval.md`; `docs/EVALUATION.md`.
- Baseline: recall@5 0.38 strict / 0.57 version-blind; recall@1 0; MRR 0.21 / 0.28.
  Answerable and should-abstain top scores overlap, so a threshold alone cannot abstain.
- Tests: 404 → 412.

## Milestone 9: chunks, embeddings and vector index (PR #21)
- Learner decisions: one chunk per clause with a context header; `bge-m3` via local Ollama;
  Neo4j vector index. No data leaves the machine (local-only `OLLAMA_URL` guard).
- `insuregraph.rag.chunks` (deterministic chunk IDs, size limit with sentence splitting,
  statistics), `insuregraph.rag.embeddings` (stdlib HTTP client, model prefixes),
  `insuregraph.graph.chunks` (`(:Chunk)-[:FROM_CLAUSE]->(:Clause)`, per-model embedding property
  and vector index, skip unchanged text, `SEARCH` clause).
- CLI: `insuregraph corpus chunks`, `neo4j embed`, `neo4j verify-embeddings`, `neo4j search`.
  Settings `EMBEDDING_MODEL`, `OLLAMA_URL`.
- Live: 139 chunks embedded in 2.8 s; re-run embeds 0; index ONLINE; verification PASS.
  `docs/EMBEDDINGS.md`, `reports/chunk_statistics.md`.
- Tests: 383 → 404.

## Milestone 8b: document graph in Neo4j (PR #20)
- `insuregraph.graph.documents`: Document, DocumentVersion (`doc@version`), Section, Clause
  (page range, source format), Table (`rows_json`), Rendition; HAS_VERSION, HAS_SECTION,
  CONTAINS_CLAUSE, HAS_TABLE, `SUPERSEDES {text_changed}`, HAS_RENDITION, and APPLIES_TO →
  Product.
- Rules: immutable versions (a changed source for a loaded version is refused); PDF parse
  canonical, with DOCX/HTML required to agree; gold never loaded.
- CLI: `insuregraph neo4j load-docs [--dry-run]`, `insuregraph neo4j verify-docs`.
- Live: 258 nodes / 297 relationships / 6 constraints; re-run creates nothing; version-aware
  policy → wording checks match the gold for all 5 policies; structured graph and query pack
  unaffected.
- Fixes: PDF table cells rejoin wrapped lines; the scorer compares cells strictly (it had hidden
  the wraps). The guard and the structured `total_nodes` check now coexist with document nodes.
- Tests: 365 → 383.

## Milestone 8a: document parsing and scoring (PR #19)
- New dependency (learner-approved): `pdfplumber>=0.11` (MIT) for PDF. DOCX and HTML are read
  with pandoc's readers.
- `insuregraph.documents`: a normalised model, one format-independent segmenter, readers
  (pdfplumber: typography, ruled tables, split-table merge, word joining; pandoc: JSON AST),
  and scoring against the authored source.
- `insuregraph corpus parse [--formats] [--report]`: parses every rendered file, refuses stale
  renders, writes normalised JSON to `build/corpus/parsed/`, and writes
  `reports/document_parsing.md`.
- Rendering: ruled tables via a generated reference DOCX (pandoc's default + table borders).
- Result: 36/36 files reproduce their source exactly (PDF, DOCX, HTML); 5 PDF clauses span
  pages. `docs/DOCUMENT_PARSING.md`.
- Tests: 349 → 365.

## Milestone 7d: gold completeness and document golden questions (PR #18)
- Gold completeness rule: every clause has a concept link or a reasoned entry in
  `corpus/gold/unannotated.csv` (never both). 28 links added for 25 clauses (138 in total; 34
  `proposed:` concepts); 22 administrative clauses listed.
- `corpus/gold/document_questions.json`: GQ-015…GQ-019 (8 cases) with answers, facts, evidence
  clauses, policy-bound version-aware cases and an abstention case.
- `insuregraph.corpus.questions`: facts must occur in cited clauses; a cited wording must be in
  force on the policy's issue date; abstention terms must be absent. Run by
  `insuregraph corpus validate`.
- Learning ledger: Milestone 7 complete; M7 GPT sync. Tests: 339 → 349.

## Milestone 7c: corpus rendering (PR #17)
- `insuregraph corpus render`: validate, then render every document version to HTML and DOCX
  (pandoc) and PDF (LibreOffice, private profile) under `build/corpus/`, with `manifest.json`
  (checksums, catalog dates, tool versions, PDF page counts).
- `corpus/render/strip-ground-truth.lua`: removes clause/section IDs, internal link targets and
  machine-only front matter; adds a visible document-control line (doc, version, effective
  dates).
- HTML and DOCX are byte-reproducible (`SOURCE_DATE_EPOCH` fixed); PDF is not, and the source
  remains the ground truth.
- Tests: 329 → 339.

## Milestone 7b: complete synthetic corpus (PR #16)
- Documents: `PW-DIS-ANY` v1, `PW-CI-PLUS` v1/v2 (exclusions change for GQ-018), `PW-TERM20`,
  `PW-TERM30`, `PW-WHOLE`, shared `CG` (claim guidelines, including the claim lifecycle), and
  brochures `BR-DIS-OWN`, `BR-CI-PLUS` (paraphrasing v2 terms from 2022).
- 12 document versions, 139 clauses; gold: 110 clause→concept and 55 clause→product links.
- Validator: every product with policies must have a policy wording; all 430 policies map to
  exactly one wording version.
- Tests: 325 → 329 (GQ-018 diff ground truth, near-duplicate products, brochure version trap,
  product without wording).

## Milestone 7a: document corpus foundation (PR #15)
- ADR-0002: document versions and effective dates live in `corpus/catalog.csv`; contiguous,
  non-overlapping versions; every policy maps to exactly one wording version. Dataset stays 1.1.0.
- `corpus/`: authoring format (pandoc Markdown, clause IDs, all content in clauses), catalog,
  first documents `DD` v1 and `PW-DIS-OWN` v1/v2 (44 clauses), gold clause→concept (31) and
  clause→product (16) links.
- `insuregraph.corpus` (source reader on pandoc's JSON AST; validator) and
  `insuregraph corpus validate`. `docs/DOCUMENT_CORPUS.md`.
- Tests: 307 → 325.

## Milestone 6: structured graph query pack (PR #14)
- `queries/golden/`: GQ-001…GQ-014 plus EX-001 (customer 360), EX-002 (claim traceability),
  EX-003 (variable-length traversal) as runnable Cypher with question, definition, parameters,
  extra cases and concepts in the header.
- `insuregraph.queries.oracle`: expected answers computed from the validated records,
  independent of Cypher. `insuregraph.queries.pack`: file checks (read-only, parameterised IDs,
  a non-empty case required) and runner.
- `insuregraph neo4j golden [--only] [--report]`; `reports/golden_questions.md`.
- Live: 21/21 cases match. Mutation run: 5 of 6 query mistakes detected; the
  `OPTIONAL MATCH` case cannot be detected on dataset 1.1.0 (documented).
- Ledger: GPT sync entries for Milestones 5 and 6. Tests: 289 → 307 (+1 opt-in live test).

## Milestone 5b: idempotent Neo4j load (PR #13)
- `insuregraph.graph.model`: property-graph model; money as integer minor units, allocations
  as basis points (exact; Neo4j has no decimal); explicit property sets; no email/phone.
- `insuregraph.graph.loader`: guard (protected `neo4j`/`system`, foreign data, offline),
  uniqueness constraints first, batched parameterised `UNWIND … MERGE`, endpoint checks.
- `insuregraph.graph.verify`: read-only reconciliation with the dataset (counts, keys,
  cardinality, unlinked customers, allocation totals, sample traversal).
- CLI: `insuregraph neo4j load [--dry-run] [--batch-size]` (quality gate + SHACL first),
  `insuregraph neo4j verify`.
- Live: 1,533 nodes / 2,595 relationships into `insuregraph`; second run created nothing;
  verification PASS; Lab 01 untouched.
- Tests: 262 → 289.

## Milestone 5a: Neo4j read-only connection check (PR #12)
- `insuregraph.graph.neo4j_check` + `insuregraph neo4j check`: connectivity and authentication,
  server version/edition, database existence/status, inventory of labels, relationships and
  constraints. Read-only by construction (`READ_QUERIES`, tested); actionable errors; password
  never printed.
- First live run: the default `neo4j` database holds the Lab 01 graph (20 nodes, different
  schema, `PR_TERM20` overlaps). Decision: load into a separate `insuregraph` database.
  `docs/NEO4J_LOADING.md`.
- Tests: 249 → 262 (fake driver; no database needed).

## Milestone 4c: SHACL reports and first GPT sync (PR #11)
- `insuregraph.validation.shacl_report`: JSON (`schema_version` 1) and Markdown rendered from one
  dict; `insuregraph rdf validate --report-dir DIR`.
- Committed `reports/shacl_validation_report.{md,json}` for the real data (test-verified, data
  SHA-256 shared with the RDF build summary).
- SPARQL result messages use compact IRIs.
- Learning ledger: first GPT sync entry (M0–M4). Milestone 4 complete.
- Tests: 239 → 249.

## Milestone 4b: SHACL entity shapes and cross-entity rules (PR #10)
- Shapes for Product, Customer, Claim and Beneficiary; `sh:lessThanOrEquals` (paid ≤ requested),
  `sh:xone` payment rule (ADR-0001 §2).
- SHACL-SPARQL rules: policyholder ≥ 18 at issue (completed years, 29 Feb), claim not before
  issue, allocations sum to 100; Warnings for beneficiary name mismatch and beneficiary = insured.
- Fixtures: `valid.ttl` (replaces `policy_valid.ttl`), `policy_invalid.ttl` with complete
  supporting records, `entities_invalid.ttl` (19 expected results + 2 silent boundaries).
- `PreparedQueryGraph`: parse each SPARQL constraint once — full-graph validation 14.8 s → 1 s.
- Real data: conforms; the only results are the 2 `beneficiary_is_insured` Warnings, matching
  the quality gate. Parity of every profiling check documented and tested.
- Tests: 234 → 239.

## Milestone 4a: SHACL Policy shape (PR #9)
- `shacl/insuregraph-shapes.ttl`: `igsh:PolicyShape` with named property shapes (cardinality,
  datatype, pattern, `sh:in`, ranges, `sh:class`, inverse path with `sh:Warning`).
- `shacl/fixtures/`: valid policy and 10 invalid policies, one defect each.
- `insuregraph.validation.shacl`: pySHACL wrapper (inference none, warnings do not fail),
  parsed `ShaclResult`s. CLI `insuregraph rdf validate`.
- Full data graph (15,688 triples) conforms. `docs/SHACL_VALIDATION.md`.
- Tests: 221 → 234 (exact expected results, OWL-vs-SHACL contrast, shapes use only ontology
  terms, meta-SHACL).

## Milestone 3b: RDF data graph (PR #8)
- `insuregraph.rdf.builder.build_graph`: mapping-driven CSV → RDF from the validated `Dataset`;
  IRIs `…/data/<type>/<id>`; typed literals checked against the mapping (no coercion); link
  integrity; PROV-O source-file provenance; roles and inverse edges left to the reasoner.
- `insuregraph rdf build`: runs the quality gate first; writes `build/rdf/insuregraph-data.ttl`
  (git-ignored) and `reports/rdf_build_summary.md` (counts, SHA-256, sample traversal).
- 15,688 triples; deterministic across processes. `docs/RDF_MODEL.md`.
- Tests: 200 → 221 (datatypes, FK-to-edge equality, dangling refs, provenance, round trip,
  OWL-RL role inference over the full graph).

## Milestone 3a: ontology 1.1.0 (PR #7)
- Ontology 1.0.0 archived in `ontology/archive/v1.0.0/`; 1.1.0 = 1.0.0 +
  `ontology/changes/v1.1.0-additions.ttl` (19 datatype properties + `designatedPerson`,
  `owl:versionInfo "1.1.0"`). No existing term changed; no new functional axioms; `currency`
  has no domain.
- `insuregraph.ontology.release` and `insuregraph ontology release [--check]`: deterministic
  Turtle and RDF/XML output.
- Mapping: 38 mapped / 0 gap / 2 excluded; validator accepts domain-less properties.
- Tests: 193 → 200.

## Milestone 2: OWL ontology inspection and mapping (PR #6)
- `insuregraph.ontology.inventory`: reads the OWL file and lists classes, properties, domains,
  ranges, inverses and functional characteristics; `reports/ontology_inventory.md`.
- `ontology/mapping/source_to_ontology.csv`: machine-readable mapping, one row per CSV column,
  status mapped / gap / excluded (17 / 21 / 2).
- `insuregraph.ontology.mapping.validate_mapping`: mapped terms must exist with the right kind,
  domain and datatype; gap terms must not exist; every contract column covered once.
- CLI: `insuregraph ontology inventory`, `insuregraph ontology mapping`.
- `docs/ONTOLOGY_MAPPING.md` completed: entity/relationship mapping, OWL vs schema, decisions
  D1–D7 (all adopted), mismatches, document-concept gap analysis.
- Tests: 171 → 193, including executable OWL-RL inference examples.

## 0.3.0 — Milestone 1: Python project foundation

### M1b — configuration, logging and CLI
- `insuregraph.config`: settings from environment > `.env` > defaults; no Neo4j defaults
  assumed; `Secret` wrapper masks the password; `.env` read without `$` interpolation;
  URI scheme/port and log level validated; `Neo4jSettings.require()` for later connection code.
- `insuregraph.log`: stderr logging with a secret-redacting filter; idempotent setup.
- `insuregraph.ingestion.gate.run_quality_gate`: contract checks + dataset rules in one call.
- `insuregraph` console script: `profile`, `validate`, `config show`; exit codes 0/1/2.
- `insuregraph.profiling`: report writing extracted (`write_reports`, `run`), output unchanged.
- `.env.example` documents precedence, URI schemes and app settings.
- Tests: 130 → 171.

### M1a — typed domain models and readers
- `insuregraph.domain.types`: strict parsers and `Annotated` field types (IDs, ISO dates,
  plain-decimal money, percentages, strict booleans, `StrEnum` vocabularies).
- `insuregraph.domain.models`: frozen, strict, extra-forbidding Pydantic models for the five
  entities, with record-level claim payment and allocation rules.
- `insuregraph.ingestion.readers`: `read_records` / `read_dataset` returning typed `Dataset`;
  collects every violation with `file:line [record] field: message`; detects duplicate keys.
- `parse_decimal` now rejects scientific notation, `NaN`/`Infinity`, `+5`, `.5`, `5.`;
  `insuregraph.profiling` reuses the shared parsers (report output unchanged).
- Tests: 72 → 130 (lax-coercion rejection cases, record rules, reader errors, model/SPECS alignment).

## 0.2.0 — Dataset v1.1.0: business-rule corrections
- **Dataset 1.1.0** (`data/raw/`), derived deterministically from the frozen v1.0.0 archive by
  `python -m insuregraph.dataset.corrections` (seed 742026). 110 field changes, all logged in
  `data/CORRECTIONS_v1.1.0.csv`:
  - 76 claims: `submitted_date` moved into `[issue_date, 2026-12-31]`.
  - 26 `APPROVED` claims: `paid_amount` set to `0.00` (approved, awaiting payment).
  - 8 policies: minor policyholder reassigned to an adult customer; insured unchanged.
- `DATASET_PROFILE.json`: version 1.1.0, `snapshot_date` 2026-12-31, provenance of corrections.
- Profiler: `claim_payment_status`, `minor_policyholder` and `future_date` are now `ERROR`s;
  `--as-of` defaults to the profile's `snapshot_date`.
- Tests: business-rule tests, correction-pass tests (determinism, idempotence, byte-identical
  round trip, committed data == regeneration) and a regression gate on `data/raw`.
- Negative fixture `tests/fixtures/negative/v1.0.0_rule_violations/` (one record per rule).
- Docs: ADR-0001 and business rules / dataset versions in `docs/DATA_MODEL.md`.

## 0.1.1 — Milestone 0: dataset reconnaissance
- Added `insuregraph.profiling`: read-only, stdlib-only CSV profiler with 23 contract and
  plausibility checks, deterministic Markdown + JSON reports in `reports/`.
- Added `tests/test_profiling.py` (clean baseline + one-defect-per-test mutations).
- Imported Lab 02 ontology into `ontology/`; archived the rest of the Lab 02 bundle in `labs/lab02/`.
- Findings: structure, keys, types, vocabularies, foreign keys and allocation totals are clean;
  76 claims are dated before their policy's issue date (ERROR, not fixed — awaiting decision).
