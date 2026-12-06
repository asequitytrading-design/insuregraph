# Guided Learning Roadmap

| Stage | Main concept | Practical output | What you should be able to explain |
|---|---|---|---|
| 0 | Data profiling and contracts | Quality report | Keys, nulls, referential integrity, domain checks |
| 1 | Python project structure | Typed models, readers, CLI, tests | Boundaries, strict validation, config, CLI |
| 2 | Ontology mapping | Mapping document + document-concept gap list | Classes, properties, domains, ranges, roles |
| 3 | RDF | RDF graph and Turtle file | Triples, IRIs, literals, namespaces, datatypes |
| 4 | SHACL | Shapes and validation report | Targets, paths, cardinality, datatype, severity |
| 5 | Neo4j ingestion | Idempotent loader | Nodes, relationships, MERGE, constraints, transactions |
| 6 | Cypher | Structured query pack (GQ-001…014) | Pattern matching, traversal, aggregation |
| 7 | Synthetic corpus | Versioned PDF/DOCX/HTML documents + gold labels | Ground truth by construction, versioning, effective dates |
| 8 | Document parsing | Normalised document model in Neo4j | Text/table/section/page extraction, provenance |
| 9 | Chunking and embeddings | Vector index with provenance | Chunking strategies, embeddings, vector similarity |
| 10 | Baseline RAG + evaluation | Baseline report | Top-k, context, citations, recall@k, faithfulness, abstention |
| 11 | Extraction and resolution | Extracted entities/relations + review list | NER, relation extraction, entity resolution, confidence |
| 12 | Semantic linking | Document ↔ graph ↔ ontology links | Version-aware linking, ontology extension, PROV-O |
| 13 | Hybrid GraphRAG | Hybrid retrieval assistant | Graph traversal + vector retrieval, evidence paths |
| 14 | Comparison and hardening | Benchmark comparison report | Regression analysis, authorization, latency, cost |

Structured foundation = stages 0–6. Unstructured pipeline = stages 7–9 and 11–12. Stage 10
establishes the baseline before graph enhancement; stage 13 requires 7–12 to be complete.

## Session format

Each Claude session should:
1. recap the previous checkpoint (from `docs/LEARNING_LEDGER.md`);
2. state the current objective and acceptance criteria;
3. teach the concepts;
4. implement one small increment;
5. run tests and explain output;
6. ask the learner to execute/inspect;
7. update the learning ledger;
8. pause for confirmation.

## Suggested learning artefacts

Maintain:
- `docs/LEARNING_LEDGER.md` for session-by-session progress, concepts learned and GPT sync entries;
- `docs/decisions/` for architecture decision records;
- `reports/` for data-quality and evaluation reports;
- `notebooks/` for exploratory work only (production logic belongs in `src/`);
- `tests/` for repeatable assertions;
- `CHANGELOG.md` for notable project changes.
