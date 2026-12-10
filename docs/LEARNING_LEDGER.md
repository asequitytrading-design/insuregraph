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
| 1b | Config, logging, CLI | ✅ Done | PR #5 |
| 2 | OWL ontology inspection and mapping | ✅ Done — PR #6 | `docs/ONTOLOGY_MAPPING.md` |
| 3 | RDF graph construction | ✅ Done — PR #7 (ontology 1.1.0), PR #8 (RDF builder) | `ontology/changes/`, §5a of `docs/ONTOLOGY_MAPPING.md` |
| 4 | SHACL validation — *start GPT sync* | 🚧 M4a Policy shape (PR #9), M4b entity + SPARQL rules done; M4c reports + GPT sync next | `docs/SHACL_VALIDATION.md` |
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

### 2026-12-10 — Session 2b: Milestone 2 ontology inspection

**Built**
- Ontology inventory tool and report; machine-readable `source_to_ontology.csv` mapping with a
  validator; CLI `insuregraph ontology inventory|mapping`; completed `docs/ONTOLOGY_MAPPING.md`.

**Findings**
- `.owl` (RDF/XML) and `.ttl` are the same graph (isomorphic, 180 triples).
- 16 classes, 13 object + 9 datatype properties, no restrictions/individuals.
- `Customer` is not connected to any role or property in the ontology.
- Only 17 of 42 CSV columns have an ontology term; 21 gaps (customers: all 11).
- 160 of 278 beneficiary persons appear on several policies → allocation belongs to the
  designation, not the person.
- `taxonomy.csv` says `PolicyPartyRole`; ontology says `PolicyParty`.

**Concepts learned**
| Concept | Takeaway |
|---|---|
| Serialisation vs graph | RDF/XML and Turtle are syntaxes; graph isomorphism proves they say the same thing |
| Open-world assumption | Missing facts are unknown, not false; OWL does not flag a missing `issueDate` |
| Domain/range = inference | `ownedBy` range `Policyholder` makes the reasoner *conclude* the customer is a Policyholder |
| Misused property re-types data | `:policyId` on a claim ⇒ the claim is inferred to be a `Policy` |
| Inverse properties | Asserting one direction implies the other; Neo4j edge direction can differ from OWL |
| Functional ≠ unique | At most one value per subject; says nothing about uniqueness across subjects |
| Honest mapping | Proposed terms are tracked as gaps and tested to not exist; no invented IRIs |

**Decisions (all adopted as recommended, 2026-12-10):** D1 roles inferred via `ownedBy`/`covers`
edges · D2 Beneficiary = designation record + new `designatedPerson` property · D4 extend the
ontology for the 21 gaps at the start of M3 (backup + `owl:versionInfo`; learner re-checks in
Protégé/HermiT) · D5 data IRIs `https://example.org/insuregraph/data/<type>/<id>` · D6 exclude
email/phone from RDF. (D3, D7 already adopted.)

**Next:** M3 — ontology extension (D4), then the RDF builder from `source_to_ontology.csv`.

**Open questions (new):** a person is "Child" on one policy and "Spouse"/"Parent" on others —
synthetic-data plausibility issue to log.

### 2026-12-10 — Session 2c: Milestone 3a ontology extension (1.1.0)

**Built**
- `ontology/archive/v1.0.0/` (frozen original), `ontology/changes/v1.1.0-additions.ttl`
  (20 new properties), regenerated `insuregraph.owl(.ttl)` at `owl:versionInfo "1.1.0"`.
- `insuregraph.ontology.release` + CLI `insuregraph ontology release [--check]`.
- Mapping now 38 mapped / 0 gap / 2 excluded; validator accepts domain-less properties.

**Findings**
- The gap-honesty check fired on all 21 rows as soon as the terms existed — the mapping is
  forced to follow the ontology.
- rdflib's RDF/XML writer orders subjects differently in each process; `.owl` output is now
  sorted so it is byte-for-byte reproducible.
- A hand edit to the `.ttl` is caught by two tests (graph isomorphism, release regeneration).

**Concepts learned**
| Concept | Takeaway |
|---|---|
| Ontology versioning | Freeze the old version, ship additions as a reviewable change, regenerate |
| Additive change | Adding terms cannot break existing data; redefining a term can |
| Domain-less property | Makes no class claim, so it is safe to share across classes |
| Functional vs `sh:maxCount` | Functional changes inference; `sh:maxCount` only reports — keep them separate |
| Serialisation determinism | Same graph ≠ same bytes; canonical order is needed for clean diffs |

**Decisions:** `currency` without domain; no new functional axioms (both in §5a).

**Learner check:** opened 1.1.0 in Protégé — HermiT reports consistent (2026-12-10).

**Next:** M3b — RDF data graph builder from `source_to_ontology.csv` (D5 IRIs, typed literals).

### 2026-12-10 — Session 2d: Milestone 3b RDF data graph

**Built**
- `insuregraph.rdf.builder` (mapping-driven ABox builder), `insuregraph.rdf.report`,
  CLI `insuregraph rdf build`, `docs/RDF_MODEL.md`, `reports/rdf_build_summary.md`.

**Findings**
- 15,688 triples; the count is derivable by hand from rows × mapped columns (RDF_MODEL §6).
- Same SHA-256 across separate processes, so the build is deterministic.
- OWL-RL over ontology + data infers exactly the policyholders/insureds in `policies.csv`, and
  no contradiction (`owl:Nothing` empty).
- Mutation testing: `Literal(date, datatype=None)` still yields `xsd:date` (rdflib infers it), so
  that mutation was ineffective. Emitting dates as plain strings broke 4 tests. Swapping
  ownedBy/covers in the mapping is caught only by the reasoner test: the builder faithfully
  follows a wrong mapping.

**Concepts learned**
| Concept | Takeaway |
|---|---|
| TBox vs ABox | Terms (ontology) and facts (data) live in separate graphs, combined only when needed |
| IRI design | Stable, opaque-enough IRIs per entity; keep the business ID as a literal too |
| Typed literals | `xsd:date`, `xsd:decimal` (lexical form kept), plain strings = `xsd:string` in RDF 1.1 |
| Asserted vs inferred | Store source facts; roles and inverse edges come from reasoning |
| PROV-O | `prov:wasDerivedFrom` links each record to its source file and dataset version |
| Deterministic serialisation | Sorted Turtle + no blank nodes/timestamps ⇒ byte-identical output |

**Next:** M4 — SHACL: Policy shape first; conforming and non-conforming RDF fixtures;
first GPT sync entry.

### 2026-12-10 — Session 2e: Milestone 4a SHACL Policy shape

**Built**
- `shacl/insuregraph-shapes.ttl` (`igsh:PolicyShape`), valid/invalid fixtures,
  `insuregraph.validation.shacl`, CLI `insuregraph rdf validate`, `docs/SHACL_VALIDATION.md`.

**Findings**
- The full 15,688-triple data graph conforms (0.3 s). The invalid fixture gives exactly the
  11 predicted results (10 Violations, 1 Warning).
- A plain-string date fails both `sh:datatype` and `sh:maxInclusive`: an incomparable value
  is reported, not skipped.
- pySHACL by default reports `conforms = false` for Warnings; we set `allow_warnings=True`.
- A typo in `sh:path` is the most dangerous shape bug: it is caught by checking every shape
  term against the ontology inventory.

**Concepts learned**
| Concept | Takeaway |
|---|---|
| Closed vs open world | SHACL reports a missing `policyId`; OWL stays silent |
| Validation vs inference | `sh:class` rejects a product as owner; OWL's range axiom re-types the product instead |
| Focus node / path / component | The three coordinates of every validation result |
| Severity | Violation fails conformance; Warning and Info only inform (with `allow_warnings`) |
| Inverse path | `[ sh:inversePath ig:beneficiaryOf ]` checks incoming edges without a reasoner |
| meta-SHACL | Shapes are data too, and can be validated |

**Next:** M4b — Customer, Claim, Beneficiary shapes; SPARQL constraints (age ≥ 18, claim
after issue, payment/status, allocation = 100); MD/JSON reports; first GPT sync.

### 2026-12-10 — Session 2f: Milestone 4b SHACL entity shapes and cross-entity rules

**Built**
- Product, Customer, Claim, Beneficiary shapes; `sh:xone` payment rule; 5 SHACL-SPARQL rules.
- Fixtures regenerated with complete supporting records; `entities_invalid.ttl`.
- `PreparedQueryGraph` in the validator; parity table with the quality gate.

**Findings**
- Real data conforms; SHACL and the quality gate report the same two warnings (BEN00490,
  BEN00510): the two validation layers agree.
- pySHACL re-parses SPARQL text per focus node: 14.8 s → 0.97 s by caching prepared queries.
- rdflib quirk: bare `FILTER(false)` does not filter.
- All 5 rule mutations caught; `sh:xone` vs `sh:or` is equivalent here (mutually exclusive
  shapes), detected only by the component name.

**Concepts learned**
| Concept | Takeaway |
|---|---|
| Property pair constraints | `sh:lessThanOrEquals` compares two values of the same node |
| Logical constraints | `sh:xone`/`sh:or` combine shapes; results point at the node, not a path |
| SHACL-SPARQL | For rules across nodes or aggregates; `$this`, `?path`, `?value`, `{?var}` messages |
| Boundary fixtures | A rule must be shown to fire AND to stay silent at the edge |
| Layer parity | Each rule lives in the right layer; the overlap is deliberate and tested |

**Next:** M4c — Markdown + JSON validation reports, CLI writes them; first GPT sync entry.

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
