# Changelog

## 0.1.0 — Learning project bootstrap
- Added guided Claude Code instructions and handover specification.
- Added deterministic synthetic insurance dataset with 350 customers.
- Added architecture, data model and learning roadmap documentation.
- Reserved package modules for ingestion, validation, graph, RAG and evaluation.

## Unreleased — Milestone 0: dataset reconnaissance
- Added `insuregraph.profiling`: read-only, stdlib-only CSV profiler with 23 contract and
  plausibility checks, deterministic Markdown + JSON reports in `reports/`.
- Added `tests/test_profiling.py` (clean baseline + one-defect-per-test mutations).
- Imported Lab 02 ontology into `ontology/`; archived the rest of the Lab 02 bundle in `labs/lab02/`.
- Findings: structure, keys, types, vocabularies, foreign keys and allocation totals are clean;
  76 claims are dated before their policy's issue date (ERROR, not fixed — awaiting decision).
