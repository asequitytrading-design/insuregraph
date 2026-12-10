# InsureGraph Learning Ledger

A running record of what has been built, what was learned, which decisions were made and what
comes next. Updated at the end of every working session and at every milestone checkpoint.

From **Milestone 4 (SHACL)** onward, each milestone closes with a **GPT sync** entry (see the
template at the end) so progress can be shared with the GPT tutor working on the same project.

---

## Milestone progress

Milestone numbering follows `HANDOVER_SPEC.md` §8 (amended 2026-12-06, PR #4).

| # | Milestone | Status | Evidence |
|---|---|---|---|
| — | Lab 01: Neo4j Desktop, first 20-node graph | ✅ Done (with GPT) | Manual; `labs/` n/a |
| — | Lab 02 Part 1: ontology in Protégé, HermiT classification | ✅ Done (with GPT) | `ontology/insuregraph.owl`, `labs/lab02/` |
| 0 | Repository and dataset reconnaissance | ✅ Done | PR #1, `reports/dataset_quality_report.md` |
| 0b | Dataset v1.1.0 business-rule corrections | ✅ Done | PR #2, ADR-0001, `data/CORRECTIONS_v1.1.0.csv` |
| 1a | Typed domain models and CSV readers | ✅ Done | PR #3 |
| 1b | Config, logging, CLI | 🔍 In review | PR #5 |
| 2 | OWL ontology inspection and mapping | ⏭ Next | — |
| 3 | RDF graph construction | ⬜ | — |
| 4 | SHACL validation — *start GPT sync* | ⬜ | — |
| 5 | Neo4j structured ingestion | ⬜ | — |
| 6 | Structured graph query pack | ⬜ | — |
| 7 | Synthetic document corpus (versioned, multi-format) | ⬜ | — |
| 8 | Document ingestion and parsing | ⬜ | — |
| 9 | Chunking, embeddings, vector index | ⬜ | — |
| 10 | Baseline vector RAG + evaluation harness | ⬜ | — |
| 11 | Entity/relation extraction, entity resolution | ⬜ | — |
| 12 | Semantic linking into the knowledge graph | ⬜ | — |
| 13 | Hybrid GraphRAG | ⬜ | — |
| 14 | Comparison, evaluation and hardening | ⬜ | — |

Legend: ✅ done · 🔍 in review · 🚧 in progress · ⏭ next · ⬜ not started

---

## Session log

### 2026-12-06 — Session 1 (Claude Code): handover, M0, dataset v1.1.0, M1a, spec amendment

**Starting point.** GPT handover package: docs, 350-customer synthetic dataset, empty package
skeleton. Ontology was not in the repo; it was in `~/Downloads/insuregraph_lab02/`.

**Built**
- Git repository → public GitHub repo; `main`/`dev` protected (PR-only, also for admins).
- Imported Lab 02 ontology; archived the rest of the Lab 02 bundle in `labs/lab02/`.
- **M0** — stdlib-only profiler (`insuregraph.profiling`): 23 contract + plausibility checks,
  deterministic Markdown/JSON report.
- **Dataset v1.1.0** — deterministic correction pass (`insuregraph.dataset.corrections`) over
  the frozen v1.0.0 archive; 110 logged field changes; negative test fixture kept.
- **M1a** — strict Pydantic models (`insuregraph.domain`) and contract-validating readers
  (`insuregraph.ingestion.readers`).
- Handover spec amended for the structured + unstructured knowledge graph (§6a, M6–M14).

**Findings**
- v1.0.0 was structurally clean (keys, types, vocabularies, FKs, allocation totals) but had
  76 claims dated before policy issue, 26 APPROVED claims with payments, and 8 minor
  policyholders.

**Concepts learned**
| Concept | Takeaway |
|---|---|
| Data contract | Columns, types, ID patterns and vocabularies declared once and checked at the boundary |
| ERROR vs WARNING | Contract violation vs plausible-but-suspicious; never auto-fix during reconnaissance |
| Record- vs dataset-level rules | One row can check `paid ≤ requested`; only the dataset can check claim date vs policy issue date |
| Deterministic correction | Per-record seeded RNG (`seed:rule:record_id`) → reproducible, row-order independent |
| Provenance of data changes | Freeze the original, log every change (old → new, rule), prove regeneration == committed data |
| Silent coercion | Pydantic lax mode accepts `"1704412800"` as a date and `"yes"` as `true`; use strict mode + own parsers |
| Byte-level fidelity | Source CSVs use CRLF; a round-trip test caught that before every line was rewritten |
| Testing the tests | Deliberately break a validator and confirm a test fails (mutation check) |
| Structured vs unstructured KG | Records give *who/what*; documents give *what it means*; value comes from linking them version-aware |

**Decisions**
- ADR-0001: claim dates within `[issue_date, snapshot 2026-12-31]`; only PAID claims carry a
  payment (APPROVED = awaiting payment); policyholder ≥ 18 on issue date; insured and
  beneficiaries may be minors.
- Fix data via correction pass (option A), not a new generator.
- Baseline vector RAG before extraction/linking, so it is measured independently.
- Author the document corpus as structured source and render to PDF/DOCX/HTML
  (ground truth by construction).

**Open questions**
- 2 beneficiaries are also the insured on the same policy (BEN00490, BEN00510): allowed?
- Product/document effective dates do not exist yet (needed in M7 for version-aware linking).
- `labs/lab02` Cypher scripts expect `taxonomy_terms.csv` (`term,parent`); repo has
  `taxonomy.csv` (`class_name,parent_class`).

**Next:** merge PRs #3 and #4 → M1b (config, logging, `insuregraph` CLI).

### 2026-12-10 — Session 2 (Claude Code): M1b configuration, logging, CLI

**Built**
- `insuregraph.config` (typed settings, `Secret`, precedence env > .env > defaults),
  `insuregraph.log` (stderr + secret redaction), `insuregraph.ingestion.gate` (one quality gate),
  `insuregraph` CLI with `profile`, `validate`, `config show`. Version 0.3.0.
- Milestone 1 acceptance met: editable install works, `insuregraph --help` works, 171 tests
  pass, no credentials tracked (`.env` ignored).

**Findings**
- `python-dotenv` expands `$VAR` inside values by default — a password like `pa$$word` would
  be silently altered. Disabled with `interpolate=False`, with a test.
- The quality gate reproduces earlier results: v1.1.0 PASS; v1.0.0 FAIL (26 contract + 110
  dataset-rule errors).

**Concepts learned**
| Concept | Takeaway |
|---|---|
| 12-factor config | Configuration lives in the environment; `.env` is a local convenience, real env wins |
| No assumed infrastructure | Missing Neo4j settings are reported at point of use, not papered over with defaults |
| Secret handling | Wrap secrets so `repr`/`str`/logs mask them; redact logs as a second layer |
| stdout vs stderr | Command output on stdout (pipeable), diagnostics on stderr |
| Exit codes as an interface | 0 / 1 (data invalid) / 2 (usage) lets scripts and CI act on results |
| Orchestration vs rules | CLI only wires things together; rules live in models, readers, profiling and the gate |
| Console scripts | `[project.scripts]` turns a function into an installed `insuregraph` command |

**Decisions**
- `argparse` (stdlib) instead of Click/Typer: three subcommands do not justify a dependency.
- Neo4j URI schemes limited to `bolt`/`neo4j` (+s, +ssc); driver's preview `http(s)` excluded.
- Known placeholder passwords (`change_me`, `password`, `neo4j`) are rejected by `require()`.

**Open questions** (carried over)
- BEN00490 / BEN00510 beneficiary-is-insured warnings; product/document effective dates (M7);
  `labs/lab02` taxonomy column names.

**Next:** merge PR #5 → **Milestone 2: OWL ontology inspection and mapping** (inspect classes,
properties, domains/ranges, inverses, namespace; complete `docs/ONTOLOGY_MAPPING.md`; document
concept gap list).

---

## GPT sync template (from Milestone 4 onward)

Copy this block for each milestone and share it with GPT. Keep it self-contained: GPT has not
seen the Claude Code sessions.

```markdown
### GPT sync — Milestone <n>: <name> (<date>)

Repository: https://github.com/asequitytrading-design/insuregraph (branch `dev`)

**Context since last sync:** <one-paragraph recap; first sync: summarise M0–M3>
**What was built:** <modules, files, commands>
**Results:** <counts, validation report summary, test results>
**Concepts I can now explain:** <list>
**Decisions made (with ADR links):** <list>
**Where I disagreed with or changed the original plan:** <list>
**Open questions for GPT:** <specific questions>
**Next milestone:** <name and acceptance criteria>
```
