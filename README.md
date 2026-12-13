# InsureGraph — GraphRAG Learning Project

A hands-on, explainable learning project for building an insurance-domain knowledge graph and GraphRAG application.

## Learning objectives

1. Understand an insurance taxonomy and OWL ontology.
2. Validate RDF data with SHACL.
3. Build a reproducible Python data pipeline.
4. Load and query an insurance knowledge graph in Neo4j.
5. Connect unstructured insurance documents to entities and relationships.
6. Build baseline RAG, then graph-enhanced retrieval.
7. Evaluate retrieval quality, groundedness, correctness and operational behaviour.

This repository is a learning environment, not an insurance underwriting or claims decision system.

## Current starting point

- Lab 01: Neo4j Desktop and a small graph were previously created interactively.
- Lab 02 Part 1: the ontology was opened in Protégé and successfully classified by HermiT.
- Lab 02 Part 2: SHACL validation is the next implementation milestone.
- A deterministic synthetic dataset is included: 350 customers and related records. See `data/DATASET_PROFILE.json`.

## Repository map

```text
insuregraph/
├── CLAUDE.md                     # Persistent instructions for Claude Code
├── HANDOVER_SPEC.md              # Detailed implementation contract and teaching plan
├── README.md
├── pyproject.toml
├── .env.example
├── .gitignore
├── data/
│   ├── raw/                      # Synthetic CSV source data
│   ├── reference/                # Taxonomy and controlled vocabularies
│   └── DATASET_PROFILE.json
├── ontology/                     # Put the validated Protégé OWL files here
├── shacl/                        # SHACL shapes authored and tested in the project
├── src/insuregraph/
│   ├── ingestion/
│   ├── validation/
│   ├── graph/
│   ├── rag/
│   └── evaluation/
├── tests/
├── notebooks/
├── scripts/
├── docs/
└── reports/
```

## Quick start

```bash
git clone <your-repository-url>
cd insuregraph
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[dev]"
cp .env.example .env
```

Configure Neo4j connection values in `.env`. Never commit `.env`.

## Command-line usage

```bash
insuregraph --help
insuregraph validate        # quality gate: exit 0 = safe to load, 1 = data invalid
insuregraph profile         # regenerate reports/dataset_quality_report.md and .json
insuregraph config show     # effective settings and their source; password masked
insuregraph rag context --retrieve "Which disability definition applies to policy POL00333?"
                            # hybrid GraphRAG: entities, graph facts with paths, scoped clauses
insuregraph eval answers --system hybrid --report reports/answer_eval_hybrid.md
                            # baseline vs hybrid GraphRAG on the golden set (local LLM)
insuregraph rag ask "Who is insured under policy POL00199?" --as customer:CUST0001
                            # one answer with cited graph facts; access checked before retrieval
insuregraph eval compare --repeat 2 --report reports/comparison.md
                            # baseline | hybrid | hybrid-v2 per category, regressions, repeatability
insuregraph ui              # local chat page on http://127.0.0.1:8765: Baseline (RAG) and
                            # Hybrid-v2 (GraphRAG + RAG) side by side, with cited evidence, source
                            # files, Cypher to verify it, and an LLM summary with a fact check
```

Exit codes: `0` success, `1` data failed validation, `2` usage or configuration error,
`3` a service the command needs (Neo4j, Ollama) is unavailable.
Retrieval settings: `RAG_K` (5), `RAG_THRESHOLD` (0.75), `RAG_FETCH` (20) in `.env`; command
flags override them for one run. Security review and open controls:
[`docs/SECURITY_REVIEW.md`](docs/SECURITY_REVIEW.md).
Logs go to stderr; set `INSUREGRAPH_LOG_LEVEL` or pass `--log-level DEBUG`.

## Recommended implementation sequence

1. Inspect and profile the CSV dataset.
2. Establish data contracts and validation rules.
3. Add the actual Protégé ontology files and inspect their namespaces.
4. Create RDF data graph and SHACL shapes; run positive and negative tests.
5. Load CSV data into Neo4j idempotently.
6. Verify counts, relationship integrity and representative Cypher queries.
7. Add insurance document corpus and entity linking.
8. Implement vector baseline RAG.
9. Add graph retrieval and compare against baseline using golden questions.
10. Add evaluation, observability, security and documentation.

Do not skip validation and data-quality gates to reach the chatbot stage quickly.

## Data

The current dataset is **v1.1.0** (snapshot date 2026-12-31), derived deterministically (seed `742026`) from the original v1.0.0 by an audited correction pass — see `docs/DATA_MODEL.md` and ADR-0001. It contains fictional people and policy data only. IDs are strings, money is decimal text, dates are ISO-8601 dates, and booleans are lowercase `true`/`false`.

Expected high-level counts are recorded in `data/DATASET_PROFILE.json`. Counts are fixed for customers and products; policy, claim and beneficiary counts are recorded there too.

## Important modelling caveat

The current learning graph uses `Customer` nodes with separate relationships for policyholder and insured roles. The ontology includes role concepts such as `Policyholder` and `Insured`. Do not silently collapse these concepts or assume a customer is always the policyholder and insured. Document the mapping and discuss whether a future model should represent `Person` plus role/participation nodes.

## Working with Claude Code

Open Claude Code at the repository root and ask it to read `CLAUDE.md` and `HANDOVER_SPEC.md` first. Ask it to begin with **Milestone 0: repository and dataset inspection**, not to generate the entire application in one pass.

Claude must teach as it builds: explain the purpose, architecture, data flow, code, commands, expected output, failure modes and verification for every step.

## Safety and scope

- No real personal data is included.
- No real insurance decisions or recommendations should be made.
- Do not put credentials, customer PII, production exports or secrets in Git.
- Treat all generated records as synthetic test fixtures.
