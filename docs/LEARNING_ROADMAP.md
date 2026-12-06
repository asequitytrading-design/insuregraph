# Guided Learning Roadmap

| Stage | Main concept | Practical output | What you should be able to explain |
|---|---|---|---|
| 0 | Data profiling and contracts | Quality report | Keys, nulls, referential integrity, domain checks |
| 1 | Python project structure | Installable package and tests | Modules, config, CLI, test boundaries |
| 2 | Ontology mapping | Mapping document | Classes, properties, domains, ranges, roles |
| 3 | RDF | RDF graph and Turtle file | Triples, IRIs, literals, namespaces, datatypes |
| 4 | SHACL | Shapes and validation report | Targets, paths, cardinality, datatype, severity |
| 5 | Neo4j ingestion | Idempotent loader | Nodes, relationships, MERGE, constraints, transactions |
| 6 | Cypher | Query pack | Pattern matching, traversal, aggregation |
| 7 | Documents | Chunked corpus and entity links | Provenance, chunking, entity resolution |
| 8 | RAG | Baseline retrieval assistant | Embeddings, top-k, context, citations |
| 9 | GraphRAG | Hybrid retrieval | Graph traversal + vector retrieval |
| 10 | Evaluation | Benchmark report | Recall, precision, faithfulness, latency, cost |

## Session format

Each Claude session should:
1. recap the previous checkpoint;
2. state the current objective and acceptance criteria;
3. teach the concepts;
4. implement one small increment;
5. run tests and explain output;
6. ask the learner to execute/inspect;
7. pause for confirmation.

## Suggested learning artefacts

Maintain:
- `docs/decisions/` for architecture decision records;
- `reports/` for data-quality and evaluation reports;
- `notebooks/` for exploratory work only (production logic belongs in `src/`);
- `tests/` for repeatable assertions;
- `CHANGELOG.md` for notable project changes.
