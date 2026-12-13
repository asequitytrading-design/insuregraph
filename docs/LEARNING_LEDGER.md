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
| 4 | SHACL validation — *start GPT sync* | ✅ Done — PR #9 (Policy shape), #10 (entities + SPARQL rules), #11 (reports + GPT sync) | `docs/SHACL_VALIDATION.md` |
| 5 | Neo4j structured ingestion | ✅ Done — PR #12 (read-only check), PR #13 (idempotent load + verification) | `docs/NEO4J_LOADING.md` |
| 6 | Structured graph query pack | ✅ Done — PR #14 | `docs/QUERY_PACK.md`, `reports/golden_questions.md` |
| 7 | Synthetic document corpus (versioned, multi-format) | ✅ Done — PR #15 (foundation), #16 (corpus), #17 (rendering), #18 (gold + questions) | `docs/DOCUMENT_CORPUS.md` |
| 8 | Document ingestion and parsing | ✅ Done — PR #19 (parsing), PR #20 (document graph) | `docs/DOCUMENT_PARSING.md` |
| 9 | Chunking, embeddings, vector index | ✅ Done — PR #21 | `docs/EMBEDDINGS.md` |
| 10 | Baseline vector RAG + evaluation harness | ✅ Done — PR #22 (M10a retrieval eval + M10b generation, answer metrics) | `docs/EVALUATION.md`, `reports/retrieval_eval.md`, `reports/answer_eval.md` |
| 11 | Entity/relation extraction, entity resolution | ✅ Done — PR #23 (rules + LLM extraction, resolution with review) | `docs/EXTRACTION.md`, `reports/extraction_*.md` |
| 12 | Semantic linking into the knowledge graph | ✅ Done — PR #24 (ontology 1.2.0, GOVERNED_BY, concept links, link SHACL + pack) | `docs/ONTOLOGY_MAPPING.md` §8, `docs/NEO4J_LOADING.md` §7, `docs/SHACL_VALIDATION.md` §9, `docs/QUERY_PACK.md` §6 |
| 13 | Hybrid GraphRAG | ✅ Done — entity resolution, graph facts with paths, scoped retrieval, comparison; PR pending | `docs/GRAPHRAG.md`, ADR-0003, `reports/*_hybrid.md` |
| 14 | Comparison, evaluation and hardening | ⏭ | — |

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

### 2026-12-10 — Session 2g: Milestone 4c SHACL reports, first GPT sync

**Built**
- `insuregraph.validation.shacl_report`: one dict rendered as JSON (`schema_version` 1) and
  Markdown; `insuregraph rdf validate --report-dir reports`.
- Committed `reports/shacl_validation_report.{md,json}` for the real data; a test rebuilds
  them in-process and compares bytes.
- SPARQL messages now use compact IRIs (`customer:CUST0148`).

**Findings**
- The validation report's data SHA-256 equals the one in `rdf_build_summary.md`, so the
  two reports provably describe the same graph.
- Report files are written only on request, so a fixture run cannot overwrite the committed
  real-data report (tested).

**Concepts learned**
| Concept | Takeaway |
|---|---|
| Report as contract | Versioned JSON for machines; Markdown from the same data for people |
| Content hashes over timestamps | Reproducible reports, and they link artefacts across steps |

**Next:** Milestone 5 — Neo4j structured ingestion.

### GPT sync — Milestone 4: SHACL validation (2026-12-10)

Repository: https://github.com/asequitytrading-design/insuregraph (branch `dev`)

**Context since last sync (first sync: M0–M3 in brief).** After Lab 01 (Neo4j Desktop) and
Lab 02 Part 1 (ontology in Protégé, HermiT), work moved to Claude Code in a Python 3.12
repository with protected `main`/`dev` branches and PR-only merges (PRs #1–#11).
- **M0** profiled the synthetic dataset: 350 customers, 6 products, 430 policies,
  189 claims, 558 beneficiary designations. It found business-rule violations: claims
  submitted before issue, APPROVED claims carrying payments, minor policyholders.
- **Dataset 1.1.0** (ADR-0001) is a deterministic, logged correction pass over a frozen 1.0.0
  archive. Its rules:
  - snapshot date 2026-12-31;
  - issue ≤ submitted ≤ snapshot;
  - only PAID claims carry a payment;
  - the policyholder is at least 18 on the issue date (completed years); the insured and
    beneficiaries may be minors.
  - Invalid originals are kept as negative fixtures.
- **M1** built a typed, strict Pydantic data contract and CSV readers, a quality gate, config
  from `.env` with masked secrets, logging, and the `insuregraph` CLI.
- **M2** inspected the actual OWL file (16 classes, 13 object and 9 datatype properties) and
  mapped all 42 CSV columns. 17 mapped, 21 were gaps and 2 were excluded (email, phone).
  An OWL-RL demo showed why `claims.policy_id` must map to `:madeUnder`, not `:policyId`:
  the domain axiom would re-type the claim as a Policy.
- **M3** extended the ontology to 1.1.0, additively, from the archived original plus a
  reviewed additions file (HermiT consistent). It then built a mapping-driven RDF data graph:
  - 15,688 triples, deterministic output;
  - IRIs `…/data/<type>/<id>`, typed literals;
  - PROV-O provenance to the source file;
  - roles and inverse edges left to the reasoner.

**What was built in M4**
- `shacl/insuregraph-shapes.ttl`: Policy, Product, Customer, Claim and Beneficiary node shapes.
  Each uses named property shapes for cardinality, datatype, pattern, `sh:in`, ranges,
  `sh:minLength` and `sh:class`.
- `sh:lessThanOrEquals` checks paid ≤ requested. A `sh:xone` of Paid/Unpaid claim shapes
  enforces ADR-0001's payment rule.
- Five SHACL-SPARQL rules:
  - policyholder ≥ 18 at issue (completed years, 29 Feb handled);
  - claim not before issue;
  - allocations sum to 100 (±0.01);
  - beneficiary name mismatch (Warning);
  - beneficiary = insured (Warning).
- Fixtures: one complete valid graph, plus invalid graphs with exactly one defect per record.
  Boundary cases that must *not* fire are included.
- A pySHACL wrapper with `inference="none"` and `allow_warnings=True` parses results into
  typed records. Output is a CLI command `insuregraph rdf validate` plus Markdown/JSON reports.

**Results**
- Real data graph: **conforms**, 0 Violations. Its only results are 2 Warnings (BEN00490 and
  BEN00510: the beneficiary is also the insured), exactly what the Python quality gate reports.
  The two validation layers agree.
- Invalid fixtures give exactly the predicted results: 10+1 for policies, 17+2 for the other
  entities. The age boundaries (18th birthday on the issue date; 29 Feb reached on 1 Mar)
  are not reported.
- 249 tests. Rules were mutation-tested: a naive year difference, a birthday off-by-one, a
  missing `ABS`, a SPARQL term typo, and a removed pattern or severity were all caught.
- Performance: pySHACL passes SPARQL text to rdflib for every focus node, and rdflib re-parses
  it each time (14.8 s). Caching prepared queries brought it to about 1 s with identical
  results.

**Concepts I can now explain**
- Open- vs closed-world assumptions, with two examples:
  - a missing policy ID: OWL is silent, SHACL reports it;
  - a product as policy owner: OWL infers it is a Policyholder, SHACL's `sh:class` rejects it.
- Focus node, path, constraint component, severity, `sh:value`, `sh:sourceShape`.
- Validation versus inference, and why validation runs with inference off.
- Property-pair, logical (`sh:xone`) and SPARQL-based constraints, and when each is needed.
- Why every rule needs a firing fixture and a silent boundary fixture.
- meta-SHACL; checking every shape term, including terms inside SPARQL text, against the
  ontology.
- Parity between validation layers: what is checked where, and why.

**Decisions made**
- D1: Policyholder and Insured roles are inferred from `ownedBy`/`covers`, not stored.
- D2: `Beneficiary` is a designation record linked to the person by `designatedPerson`.
- D4: ontology 1.1.0 is additive only, with no new functional axioms; `:currency` has no
  domain.
- D5: data IRI pattern. D6: no email or phone in RDF.
- D7: OWL holds meaning; SHACL checks data; Pydantic checks the source contract; Neo4j enforces
  uniqueness.
- ADR-0001 sets the business rules.
- SHACL decisions:
  - inference none; Warnings do not fail validation;
  - named property shapes;
  - the snapshot date is a literal in the shapes;
  - CSV-lexical checks (header, whitespace, decimal places) stay in the source contract.

**Where I disagreed with or changed the original plan**
- No data generator existed, so dataset 1.1.0 is a logged correction pass rather than a
  regeneration.
- The ontology was extended in M3a, before SHACL, because SHACL needed properties the
  ontology lacked (`dateOfBirth`, `claimStatus`, `submittedDate`, `allocationPct`).
- SHACL covers all entities and the cross-entity rules, not only the Policy shape.

**Open questions for GPT**
1. **Snapshot date in shapes.** `sh:maxInclusive "2026-12-31"` ties the shapes to one dataset
   version. Is a SPARQL rule reading the date from a dataset node better, or should shapes be
   versioned with the data?
2. **Beneficiary modelling.** Should `Beneficiary` be renamed `BeneficiaryDesignation` in
   ontology 1.2.0 (OWL comment says "person or entity")? If so, how should individuals migrate?
3. **Roles.** When guardians or role dates arrive, should roles become per-policy participation
   nodes (n-ary relations)? How would that change the Neo4j model?
4. **Functional properties.** Should the new ID properties (`customerId`, `beneficiaryId`) be
   `owl:FunctionalProperty` like `policyId`? Or is SHACL `sh:maxCount 1` enough?
5. **M5 source for Neo4j.** Should Neo4j load from the validated Python `Dataset` (plain driver,
   `MERGE` on business keys)? Or from the validated RDF via neosemantics (n10s), so that only
   SHACL-conforming data reaches Neo4j?
6. **Data plausibility.** BEN00490/BEN00510 (beneficiary = insured): keep as a Warning or make
   it a rule? One person is "Child" on one policy and "Spouse" or "Parent" on others. Should
   the next dataset version fix relationships, or is that realistic noise?

**Next milestone:** M5 — Neo4j structured ingestion.
- Tasks: a safe local connection (from `.env`, nothing assumed), uniqueness constraints, and
  idempotent batched parameterised loads of products, customers, policies, beneficiaries and
  claims. Relationship direction and role semantics must be preserved.
- Acceptance:
  - a repeat run creates no duplicates;
  - node and relationship counts reconcile to the CSVs;
  - orphan checks pass;
  - sample Cypher queries return the expected records;
  - no destructive database operations.

### 2026-12-12 — Session 3: Milestone 5a Neo4j read-only connection check

**Built**
- `insuregraph neo4j check`: connect, identify the server, describe the configured database.
  Read-only by construction; tested with a fake driver.

**Findings**
- Server: Neo4j Enterprise 2026.10.2 on `localhost:7687`.
- The default `neo4j` database holds the Lab 01 graph (20 nodes, 5 uniqueness constraints).
  Its property schema differs from the dataset's, and `PR_TERM20` exists in both.
- The driver docs say `RoutingControl.READ` is routing, not access control.

**Concepts learned**
| Concept | Takeaway |
|---|---|
| Inspect before you write | A read-only inventory found a collision a load would have caused silently |
| Read routing ≠ read-only | Safety must come from the statements, not the driver flag |
| Database per purpose | Enterprise supports several databases; isolate experiments from the real load |

**Decisions:** Neo4j loads from the validated `Dataset` (n10s deferred). Target database:
a new `insuregraph`, created by the learner; Lab 01 stays in `neo4j`.

**Learner check:** created `insuregraph`; `insuregraph neo4j check` reports it online with
0 nodes and no constraints.

**Next:** M5b: uniqueness constraints and an idempotent batched load.

### 2026-12-12 — Session 3b: Milestone 5b idempotent Neo4j load

**Built**
- `graph.model` (graph model, exact integer money/percent), `graph.loader` (guard,
  constraints, batched `UNWIND … MERGE`), `graph.verify` (reconciliation);
  CLI `neo4j load [--dry-run]` and `neo4j verify`.

**Findings**
- Run 1: 1,533 nodes, 2,595 relationships, 5 constraints. Run 2: 0 / 0 / 0. Verification PASS
  (12 count checks, 19 integrity checks). Lab 01 untouched.
- "Properties set" is non-zero on re-run: idempotent means the same end state, not no work.
- Mutation testing found a gap: the missing-endpoint test was caught by the *node* check first,
  so the relationship check was untested. Fixed with a dataset whose policies reference a
  product that is never loaded.
- The fake graph cannot prove `MERGE` semantics; only the live second run can.

**Concepts learned**
| Concept | Takeaway |
|---|---|
| `MERGE` on a constrained key | Find-or-create; the uniqueness constraint backs it with an index and guards races |
| `UNWIND $rows` batching | One parameterised query per batch, one transaction per batch |
| Labels are not parameters | Build them from constants, never from data |
| No decimal in Neo4j | Integer minor units / basis points keep money exact |
| Reconciliation | Expected values come from the source data, not from the graph |

**Next:** M5 GPT sync, then Milestone 6, the structured graph query pack (golden questions over Neo4j).

### GPT sync — Milestone 5: Neo4j structured ingestion (2026-12-12)

Repository: https://github.com/asequitytrading-design/insuregraph (branch `dev`)

**Context since last sync:** M4 (SHACL) closed with the real RDF graph conforming. M5 loads the
same validated data into Neo4j as the operational property graph.

**What was built**
- `insuregraph neo4j check`: a read-only connection check and inventory. All statements are in
  one list, and a test rejects write clauses.
- `insuregraph neo4j load`:
  - runs the quality gate, RDF build and SHACL **before** connecting;
  - guards the target database;
  - creates uniqueness constraints first;
  - loads in batches, with parameterised `UNWIND $rows … MERGE`;
  - detects missing relationship endpoints.
- `insuregraph neo4j verify`: a read-only reconciliation with the CSVs.

**Results**
- The first check found the Lab 01 graph in the default `neo4j` database (different schema;
  `PR_TERM20` overlaps). The load goes to a separate `insuregraph` database instead. Lab 01 is
  untouched.
- 1,533 nodes, 2,595 relationships, 5 constraints. Re-runs create 0. Verification passes
  (12 counts, 19 integrity checks).

**Concepts I can now explain**
- `MERGE` on a constrained key, and why constraints come first.
- `UNWIND` batching; one transaction per batch.
- Why labels cannot be parameters.
- Read routing is not access control.
- "Idempotent" means the same end state, not zero writes: properties are still set on re-run.

**Decisions**
- Neo4j loads from the validated Python `Dataset` (answering my question 5 from the M4 sync).
  n10s is deferred, as `docs/ARCHITECTURE.md` says.
- Money is stored as **integer minor units** and allocations as **basis points**, because
  Neo4j has no decimal type and floats are inexact.
- `email`/`phone` are not loaded.
- `(Beneficiary)-[:IS_PERSON]->(Customer)` implements D2.

**Where the plan changed:** the database inventory before the first write changed the target
database.

**Open questions for GPT**
1. Is loading from the validated `Dataset` reasonable for keeping Neo4j and RDF consistent,
   with SHACL as the gate, or should Neo4j be loaded *from* the RDF (n10s) to have one path?
2. Integer minor units versus string decimals in Neo4j: which is better for later GraphRAG
   answers that quote amounts?
3. Stale properties: `SET n += props` never removes a property that the source drops. Should
   the loader replace the whole property map (`SET n = props`) instead?

**Next milestone:** M6, the structured graph query pack (below).

### GPT sync — Milestone 6: structured graph query pack (2026-12-12)

Repository: https://github.com/asequitytrading-design/insuregraph (branch `dev`)

**Context since last sync:** the graph is in Neo4j (M5). M6 makes it answer the golden questions
reliably. This is the baseline any later GraphRAG answer must match.

**What was built**
- 17 Cypher files in `queries/golden/`: GQ-001…014, plus customer 360, claim traceability and a
  variable-length traversal. Each has a precise *definition*, parameters and extra cases in its
  header.
- An **oracle**: plain-Python answers computed from the validated CSV records, independent of
  Cypher.
- `insuregraph neo4j golden`: compares the two on the live graph (read-only) and writes
  `reports/golden_questions.md`.

**Results**
- 21/21 cases match.
- Five deliberate query mistakes were detected, among them a flipped comparison, an off-by-one
  threshold, a forgotten role and the wrong role.
- One was *not* detectable: `OPTIONAL MATCH` → `MATCH` in GQ-007. Every policy has a
  beneficiary in dataset 1.1.0, so the difference never shows.

**Concepts I can now explain**
- `MATCH` direction, `OPTIONAL MATCH`, `WITH` stages.
- Aggregation and `WITH … WHERE` (HAVING), implicit grouping.
- Anti-match with `NOT EXISTS {}`.
- `UNION ALL`, `COLLECT {}` subqueries.
- Variable-length paths and relationship uniqueness within a path.

**Decisions**
- Ambiguous questions get written definitions:
  - GQ-008 "customers" means the policyholder (15 policies, not 10);
  - GQ-013 "no policy relationship" includes beneficiary designations (16, not 74).
- An empty answer is never the only test case: GQ-004/005 add POL00012, and EX-003 uses
  CUST0023.

**Where the plan changed:** three exploration queries were added for the spec's "customer 360,
claim traceability" items and to cover variable-length traversal.

**Open questions for GPT**
1. Are these definitions of GQ-008 and GQ-013 what you intended when the questions were
   written?
2. How should golden questions carry their definitions into M10 (RAG evaluation): as part of
   the question text, or as hidden grading rules?
3. The pack cannot catch the GQ-007 `OPTIONAL MATCH` mistake on this data. Should dataset 1.2.0
   add a policy without beneficiaries on purpose? It would be a SHACL Warning case.

**Next milestone:** M7, the synthetic document corpus (versioned, multi-format). The documents
need **product and document effective dates**, which the dataset does not have yet. That is an
open question since M0.

### 2026-12-12 — Session 4: Milestone 7a document corpus foundation

**Built**
- ADR-0002 (effective dates in a corpus catalog), the authoring format, `corpus/catalog.csv`,
  `DD` v1 and `PW-DIS-OWN` v1/v2, gold annotations, `insuregraph corpus validate`.

**Decisions (learner)**
- Effective dates go in the corpus catalog; the dataset stays 1.1.0.
- Toolchain: pandoc + LibreOffice.
- Corpus: focused and driven by the golden questions (about 13 document versions).

**Findings**
- A 2022-01-01 boundary splits each product's policies roughly in half (PR_DIS_OWN: 29 / 37),
  so version-aware linking (GQ-016) is non-trivial.
- Pandoc's JSON AST makes a dependable source parser, so validator and renderer agree on the
  structure.

**Concepts learned**
| Concept | Takeaway |
|---|---|
| Ground truth by construction | Author structure first and render later, so parsing can be scored |
| Stable clause identity | The ID survives versions; text changes are diffs under equal IDs |
| Effective dating | "In force on date d" needs contiguous, non-overlapping intervals |
| Honest concept links | `proposed:` names for concepts the ontology lacks, checked like the M2 gaps |

**Next:** M7b, the remaining documents.

### 2026-12-12 — Session 4b: Milestone 7b complete corpus

**Built**
- 9 more document versions: the any-occupation, critical-illness v1/v2, Term 20, Term 30 and
  Whole Life wordings, the shared claim guidelines, and two brochures.
- Gold: 110 concept links and 55 product links.

**Findings**
- All 430 policies map to exactly one wording version.
- Traps built in deliberately:
  - near-duplicate products;
  - a brochure that paraphrases only v2;
  - critical-illness exclusions that change between versions;
  - a shared claim guide with clause-level product links.
- Adding rows to the catalog made four negative tests ambiguous; the "occurs exactly once"
  guard in the test helper caught it, and the anchors now include the source path.

**Next:** M7c, rendering to HTML/DOCX/PDF.

### 2026-12-12 — Session 4c: Milestone 7c rendering

**Built**
- `insuregraph corpus render`, a pandoc Lua filter that strips ground truth, and the render
  manifest.

**Findings**
- Default pandoc HTML would have leaked every clause ID (`id="PW-DIS-OWN-4.1"`,
  `href="#DD-2.1"`). The filter removes them, and leak tests catch a regression (mutation
  verified).
- pandoc output is reproducible with `SOURCE_DATE_EPOCH`; LibreOffice PDFs are not.
- A clause spans a page break in the PDF (lead text on p.1, table on p.2), so page provenance
  must be a range.

**Concepts learned**
| Concept | Takeaway |
|---|---|
| Ground-truth leakage | Rendered test data must not contain the answers the parser is scored on |
| Rendering as a view | Source = truth; HTML/DOCX/PDF are lossy views with format-specific quirks |
| Reproducible builds | `SOURCE_DATE_EPOCH` makes timestamped formats deterministic where tools honour it |

**Next:** M7d, then the M7 GPT sync.

### 2026-12-12 — Session 4d: Milestone 7d gold completeness and document questions

**Built**
- A gold completeness rule and `unannotated.csv`, 28 new concept links (25 clauses), and
  `document_questions.json` (GQ-015…019) with a consistency validator.

**Findings**
- The review showed that "annotate the interesting clauses" leaves silent gaps (defined terms
  such as monthly income). The completeness rule makes every omission explicit.
- Writing gold answers forced concrete version-aware cases: a 2017 PR_DIS_OWN policy must get
  90 days from v1, even though the current brochure says 60.

**Concepts learned**
| Concept | Takeaway |
|---|---|
| Self-consistent gold | Gold facts must be traceable to cited text, or the benchmark itself is wrong |
| Abstention needs proof | "No evidence" is a claim about the whole corpus; check it |
| Version-aware evaluation | The right answer depends on the policy's issue date, not on the newest document |

### GPT sync — Milestone 7: synthetic document corpus (2026-12-12)

Repository: https://github.com/asequitytrading-design/insuregraph (branch `dev`)

**Context since last sync:** the structured graph is verified (M6 query pack, 21/21). M7 starts
the unstructured side: fictional insurance documents with known answers, so later parsing,
linking and GraphRAG can be scored.

**What was built**
- **ADR-0002.** Document versions and effective dates live in `corpus/catalog.csv`, not in the
  structured dataset. Versions are contiguous and non-overlapping, and every policy maps to
  exactly one wording version (2022-01-01 boundary for versioned wordings).
- **Authoring format.** pandoc Markdown in which every sentence sits inside a clause with a
  stable ID (`PW-DIS-OWN-4.1`). Clause IDs persist across versions, and cross-references are
  links to clause IDs.
- **Corpus.** 12 document versions, 139 clauses:
  - six policy wordings (own-occupation and critical illness each in v1 and v2);
  - shared disability definitions;
  - shared claim guidelines;
  - two brochures.
- **Gold data.**
  - 138 clause→concept links (`DEFINES`/`MENTIONS`/`EXCLUDES`), using ontology classes or
    honest `proposed:` names (34);
  - 55 clause→product links;
  - a completeness rule;
  - GQ-015…019 with evidence clauses, facts and policy-bound version-aware cases.
- **Rendering.** HTML, DOCX and PDF via pandoc + LibreOffice. A Lua filter strips clause IDs
  and links so parsers cannot read the answers; HTML and DOCX are byte-reproducible.
- **Validation.** `insuregraph corpus validate` and `insuregraph corpus render`; 349 tests.

**Results**
- Coverage: all 430 policies map to exactly one wording version (for example, PR_DIS_OWN v1=29,
  v2=37; PR_CI_PLUS v1=36, v2=31).
- Traps were built in on purpose:
  - near-duplicate products (own vs any occupation; Term 20 vs Term 30);
  - brochures that paraphrase only v2;
  - critical-illness exclusions that change between versions;
  - a claim guide shared by several products, with clause-level product links;
  - an unanswerable question (GQ-019).
- Default pandoc HTML leaked every clause ID. The filter fixes this, and a test catches a
  regression.

**Concepts I can now explain**
- Ground truth by construction, and why rendered test data must not contain the answers.
- Effective dating and version-aware answering.
- Stable identity across document versions (diff by clause ID).
- Self-consistent gold data (facts traceable to cited text) and provable abstention.
- Reproducible rendering with `SOURCE_DATE_EPOCH`.

**Decisions made**
- ADR-0002, the effective-dates catalog.
- Toolchain: pandoc + LibreOffice (no new Python packages).
- A focused corpus driven by the golden questions.
- Gold relations are `DEFINES`/`MENTIONS`/`EXCLUDES`.
- Rendered files are build outputs, not committed.

**Where I disagreed with or changed the original plan**
- Added `EXCLUDES` to the gold relations: exclusion clauses neither define nor merely mention a
  concept.
- Brochures are dated from 2022 so that they can act as version traps.
- GQ-019 is concrete (a dental limit for Whole Life), and the test proves that abstaining is
  correct.

**Open questions for GPT**
1. **Ontology extension.** The gold uses 34 `proposed:` concepts. Should the next ontology
   version add all of them? Or should it split into a domain module (WaitingPeriod, Exclusion
   types) and keep document concepts (Clause, Section, DocumentVersion) in a separate module,
   as HANDOVER_SPEC §6a suggests?
2. **Modelling exclusions.** `EXCLUDES proposed:SelfInjury` makes each excluded cause a concept.
   Is an `Exclusion` class with a "cause" property better for GraphRAG reasoning about what is
   excluded?
3. **Brochure authority.** Should the graph mark brochures as non-authoritative (e.g. an
   `authority` level), so that retrieval prefers the wording? Or should that be the generator's
   job?
4. **M8 parser choice.** PDF parsing needs a new dependency (e.g. pdfplumber, pypdf, docling,
   unstructured). Which would you recommend for table extraction and page provenance on these
   simple, born-digital PDFs?
5. **Page ranges.** A clause can span a page break (PW-DIS-OWN 3.2). Store `page_start`/
   `page_end` on the clause, or attach pages only to chunks?

**Next milestone:** M8, document ingestion and parsing.
- Tasks: parse PDF, DOCX and HTML into one normalised document model (text, tables, sections,
  clauses, pages, metadata, version, checksum), and load the Document/Section/Clause structure
  into Neo4j idempotently, with provenance.
- Acceptance: section and clause recall per format against the authored source; tables
  extracted as tables.

### 2026-12-12 — Session 5: Milestone 8a document parsing

**Decisions (learner):** pdfplumber for PDF; pandoc readers for DOCX/HTML; ruled tables.

**Built**
- Normalised model, shared segmenter, PDF and pandoc readers, scoring, `insuregraph corpus parse`.

**Findings**
- Borderless tables are invisible to pdfplumber's line strategy, and its text strategy turns
  whole pages into tables. Ruling the tables fixed it.
- A table split across pages, with its header repeated, needs merging.
- PDF text reconstruction needs two rules: join touching words (font changes split words), and
  continue a line that ends in "-".
- After the fixes, 36/36 files reproduce their source exactly; 5 clauses span pages.

**Concepts learned**
| Concept | Takeaway |
|---|---|
| Format readers vs one segmenter | Isolate format quirks; share the structure logic |
| PDF is glyphs, not structure | Structure is inferred from font size, weight and position |
| Scoring against ground truth | Recall, precision and exact text per format turn "looks right" into numbers |
| Limits of a clean benchmark | 100% here proves losslessness, not robustness to messy documents |

**Next:** M8b, loading Document/Section/Clause into Neo4j idempotently, with provenance.

### 2026-12-12 — Session 5b: Milestone 8b document graph

**Built**
- The document graph model and loader (immutable versions, PDF canonical with cross-format
  agreement, `SUPERSEDES` diffs), `neo4j load-docs`/`verify-docs`.

**Findings**
- The cross-format agreement check caught PDF table cells that kept their line wraps. The M8a
  scorer had reported 100%, because it collapsed whitespace. A lenient metric hides defects.
- One database now holds two graphs, so the M5 guard and `total_nodes` check had to become
  label-aware.
- The graph answers GQ-016 (version-aware wording) and GQ-018 (exclusion diff) with plain Cypher,
  matching the gold exactly.

**Concepts learned**
| Concept | Takeaway |
|---|---|
| Immutable versions | Identity = (document, version); a content change requires a new version |
| Canonical source + agreement | Pick one rendition to load; use the others as a check without ground truth |
| Diff as structure | `SUPERSEDES {text_changed}` turns "what changed?" into a traversal |
| Don't load the answer key | Gold stays outside the system it evaluates |

### GPT sync — Milestone 8: document ingestion and parsing (2026-12-12)

Repository: https://github.com/asequitytrading-design/insuregraph (branch `dev`)

**Context since last sync:** M7 produced a fictional, versioned corpus (12 document versions,
139 clauses) with gold answers, rendered to PDF/DOCX/HTML without the answers. M8 parses it
back and loads it into Neo4j next to the structured graph.

**What was built**
- **Parsing.** pdfplumber for PDF (new dependency, MIT) and pandoc readers for DOCX/HTML. Each
  reader emits one block stream; one shared segmenter recovers sections and clauses from visible
  text (control line, numbered headings, bold clause leads).
- **Scoring against the source.** Metadata, section/clause recall and precision, exact clause
  text, strict table cells, and PDF page ranges.
- **Document graph.**
  - nodes: Document, DocumentVersion (`doc@version`, immutable), Section, Clause (page range),
    Table, Rendition;
  - `SUPERSEDES {text_changed}` between versions;
  - `APPLIES_TO` linking to the structured Product nodes.

**Results**
- 36/36 rendered files reproduce their source exactly (PDF, DOCX, HTML). 5 PDF clauses span
  pages.
- Graph: 258 nodes and 297 relationships; a re-run creates nothing.
- A version-aware query resolves every gold policy to its gold wording version, and the GQ-018
  diff matches the gold.
- The structured graph and the query pack are unaffected (21/21).

**Problems met and fixed**
- Borderless tables are invisible to PDF line detection. Fix: ruled tables in rendering.
- A table split across pages with a repeated header. Fix: merge, and drop the repeated header.
- Font changes split words ("occupation ."). Fix: join words that touch.
- Wrap at a hyphen ("self- injury"). Fix: continue the line without a space.
- **Table cells kept their line wraps, and the lenient scorer hid it.** Found by the
  cross-format check; fixed in both the reader and the scorer.

**Concepts I can now explain**
- PDF is glyphs, not structure: typography-based reconstruction.
- Shared segmentation behind format-specific readers.
- Scoring parsers against ground truth, and why lenient metrics are dangerous.
- Immutable document versions; canonical rendition plus cross-format agreement.
- Version-aware traversal.
- Why gold must not be loaded.

**Decisions made**
- pdfplumber + pandoc readers; ruled tables.
- PDF canonical; versions immutable; gold never loaded.
- Policy → wording stays a query until M12.

**Where I changed the plan**
- Rendering changed (ruled tables) to make PDF tables detectable. Borderless tables are left as
  a later, harder test case.

**Open questions for GPT**
1. **Borderless tables.** Is a borderless-table test document worth adding before M9? Or are
   chunking and embeddings more valuable now?
2. **Clause vs chunk.** Our clauses are short (one paragraph or table). Should M9 chunk = clause
   (with document/section context prepended), or should it merge small clauses up to a token
   budget?
3. **Embedding model.** For a local-first setup on Apple Silicon (Ollama available), which
   embedding model would you start with, and should the vector index live in Neo4j (native
   vector index) or a separate store?
4. **Materialising GOVERNED_BY.** Should `(:Policy)-[:GOVERNED_BY]->(:DocumentVersion)` be
   materialised in M12, or kept as a query, given that it is derivable from effective dates?

**Next milestone:** M9, chunking, embeddings and a vector index. Chunks keep provenance
(document, version, section, clause, page); the embedding model is configurable, with local
preferred.

### 2026-12-12 — Session 6: Milestone 9 chunks, embeddings, vector index

**Decisions (learner):** clause = chunk with a context header; bge-m3 via local Ollama; Neo4j
vector index.

**Built**
- Chunker, local embedding client, Chunk nodes with a per-model vector index, and the CLI
  commands `corpus chunks`, `neo4j embed`, `verify-embeddings` and `search`.

**Findings**
- 139 chunks, embedded in 2.8 s; a re-run skips all of them.
- Neo4j 2026.x deprecates `db.index.vector.queryNodes`, so the code uses the `SEARCH` clause.
- **Vector search cannot tell versions apart:** v1 and v2 of the waiting-period clause score
  0.8624 vs 0.8643, but say 90 vs 60 days.

**Concepts learned**
| Concept | Takeaway |
|---|---|
| Context headers | Embedding only "4.1 Waiting period…" loses product and version; a header restores them |
| Content-addressed re-embedding | Store the hash of what was embedded; recompute only on change |
| Data-transfer guard | Enforce "local only" in code, not just in documentation |
| Limits of similarity | Near-identical text with different validity dates needs structure, not vectors |
| Vocabulary mismatch | "exclusions" never appears in the corpus ("What we do not cover"), so vectors rank "covered conditions" first and find 1 of 5 exclusions |

### GPT sync — Milestone 9: chunking, embeddings and vector index (2026-12-12)

Repository: https://github.com/asequitytrading-design/insuregraph (branch `dev`)

**Context since last sync:** M8 loaded the parsed documents into Neo4j (Document, Version,
Section, Clause, Table; `SUPERSEDES` between versions; `APPLIES_TO` linking to products). M9
adds the retrieval layer that the M10 baseline RAG will use.

**What was built**
- **Chunking.** One chunk per clause, with a header ("<title> — <doc> version <n> (in force …)
  / Section <n>: <title>"). Tables are written as rows, and a size limit splits long clauses at
  sentence ends.
- **Embeddings.** bge-m3 (1024 dimensions) through local Ollama, using a stdlib HTTP client.
  The client refuses any non-local host.
- **Storage.**
  - `(:Chunk)-[:FROM_CLAUSE]->(:Clause)` in the same Neo4j database;
  - an embedding property and a vector index **per model** (cosine);
  - only chunks whose text hash changed are re-embedded;
  - search uses Cypher's `SEARCH` clause.

**Results**
- 139 chunks (median 277 characters, none split). Embedded in 2.8 s; a re-run embeds 0.
- Index ONLINE; every chunk traces to its clause and page range.
- The first search finds the right clause, but **v1 and v2 tie** (0.8624 vs 0.8643) while
  stating 90 vs 60 days.

**Concepts I can now explain**
- Structure-aware chunking and context headers.
- Embedding model trade-offs (dimensions, prefixes, local vs remote).
- Vector indexes and cosine similarity.
- Idempotent embedding by content hash.
- Why similarity alone cannot do version-aware retrieval.

**Decisions made**
- Clause = chunk; bge-m3; Neo4j vector index.
- One index per model, to allow model comparison in M10.
- Local-only enforced in code.

**Open questions for GPT**
1. **Header in the embedding or in metadata only?** Do you expect the context header to help or
   hurt retrieval (more topical overlap between chunks of the same document)? Should M10 compare
   "header embedded" against "body only, header as metadata filter"?
2. **Evaluation set size.** The document golden questions have 8 cases. What is a sensible
   minimum for recall@k/MRR to mean something? Should we add paraphrased variants per question?
3. **Generation model for M10.** Locally available: qwen3/qwen3.5 (4B, 9B), gemma4 (e4b),
   gpt-oss 20B. Which would you use for grounded, citation-bearing answers, and how should
   abstention (GQ-019) be enforced: by prompt, by a retrieval-score threshold, or both?
4. **Version filtering in the baseline.** Should the *baseline* RAG be allowed to filter chunks
   by effective date when a policy is named, or must that stay out so M13 can show the graph's
   added value?

**Next milestone:** M10, the baseline vector RAG and evaluation harness.
- Top-k retrieval, context assembly and grounded answers with citations.
- Retrieval metrics (precision@k, recall@k, MRR) against the gold evidence, plus answer
  correctness, faithfulness and abstention.
- The generation model is configurable; it is local unless the learner approves otherwise.

### 2026-12-12 — Session 6b: Milestone 10a retrieval evaluation

**Decisions (learner):** qwen3.5:9b for generation; abstain by prompt + threshold; pure vector
baseline (no date filter).

**Built**
- The golden set as 22 evaluation cases; retrieval metrics, strict and version-blind;
  `insuregraph eval retrieval`.

**Findings**
- recall@1 = 0: the gold clause is never first. "In force at its issue date" pulls clause 1.1
  ("This version applies to policies issued…") above the definition.
- The version gap, measured: recall@5 0.38 strict against 0.57 version-blind.
- Answerable and should-abstain top-1 scores overlap (0.767–0.847 against 0.711–0.836), so a
  threshold alone cannot implement abstention.

**Concepts learned**
| Concept | Takeaway |
|---|---|
| Retrieval before generation | Measure what the model is given before judging what it says |
| precision@k / recall@k / MRR | Coverage of the evidence vs ranking quality |
| Strict vs relaxed relevance | Two views of one result isolate a specific failure (versions) |
| Calibrating thresholds on data | Overlapping score ranges mean a score cannot decide answerability |

**Next:** M10b, generation with qwen3.5:9b, answer metrics and abstention.

### 2026-12-12 — Session 6c: Milestone 10b generation and answer metrics

**Decisions (learner):** faithfulness as a lexical proxy (no LLM judge for the baseline);
record the baseline results as they are, with no tuning, so M13 shows what the graph adds.

**Built**
- Answer scoring without a second model: outcomes, fact recall, citations (strict and
  version-blind), invented citations, a faithfulness proxy, tokens and latency.
- `insuregraph eval answers` and `reports/answer_eval.md`; tests for the JSON contract and both
  abstention safeguards.

**Findings**
- Safe but unhelpful: 0 unsupported answers, 0 invented citations; 14/14 structured and the
  dental question refused correctly. But 6 of 7 answerable cases refused.
- 4 refusals are retrieval misses (gold clause ranked 7–13, outside the top 5).
- 2 refusals (GQ-017#1, #2) had the right clause in view but couldn't tell which product or
  version policy POL00255 is: the documents don't say, the graph does.
- The one answer (GQ-015) named clauses instead of stating them: fact recall 0.

**Concepts learned**
| Concept | Takeaway |
|---|---|
| Structured outputs | A JSON schema makes abstention and citations fields to check, not text to search |
| Outcome classes | Accuracy alone hides whether errors are refusals or fabrications |
| Retrieval vs generation errors | Cross-check refusals with retrieval ranks before blaming the model |
| Faithfulness proxies | Lexical checks are deterministic and cheap; they can't judge paraphrase |
| Entity resolution gap | A document system can't map a policy ID to its product and version |

**Next:** open the M10 PR into `dev`; then M11 (entity/relation extraction, entity resolution).

### GPT sync — Milestone 10: baseline vector RAG and evaluation harness (2026-12-12)

Repository: https://github.com/asequitytrading-design/insuregraph (branch `dev`)

**Context since last sync:** M9 built clause chunks, bge-m3 embeddings and a Neo4j vector index.
M10 builds the pure vector RAG baseline and the evaluation harness every later system (GraphRAG
in M13) is scored with.

**What was built**
- A golden set of 22 cases: 14 structured questions (a documents-only system should abstain),
  7 document cases with version-specific gold clauses and facts, 1 no-evidence case.
- M10a: retrieval metrics (precision@k, recall@k, MRR), strict and version-blind.
- M10b: qwen3.5:9b via local Ollama with a JSON schema `{answer, citations,
  insufficient_evidence}`; abstain below a 0.75 top score without calling the model, or when
  the model says so; answer metrics computed without another model.

**Results**
- Retrieval: recall@1 0; recall@5 0.38 strict / 0.57 version-blind; answerable and
  unanswerable top scores overlap (0.767–0.847 against 0.711–0.836).
- Answers: abstention accuracy 0.727; 0 unsupported answers, 0 invented citations; 6 of 7
  answerable cases refused: 4 because the gold clause was outside the top 5, 2 because the
  documents can't say which product/version a policy is. The one answer named clauses instead
  of stating them (fact recall 0). 17 model calls, 1.3 s per case, all local.
- Tests: 404 → 430.

**Concepts I can now explain**
- Evaluating retrieval before generation; precision@k, recall@k, MRR; strict vs relaxed
  relevance.
- Why a similarity threshold can't decide answerability when score ranges overlap.
- Structured outputs for machine-checkable answers; outcome classes; lexical faithfulness.
- Separating retrieval errors from generation errors.

**Decisions made**
- qwen3.5:9b, local only; abstention by prompt and threshold; pure vector baseline (no date
  filter); lexical faithfulness proxy; results recorded as is, without tuning.

**Where I disagreed with or changed the original plan**
- Kept the baseline untuned (no prompt change for GQ-015, no larger k) to keep the M13
  comparison clean.

**Open questions for GPT**
1. **k vs precision.** 4 refusals are retrieval misses at ranks 7–13. Should GraphRAG widen k,
   re-rank, or filter by the policy's product and issue date first? What does the literature
   suggest for version-sensitive corpora?
2. **Gold expectations.** GQ-016/017 expect answers that need graph facts. Should the baseline
   count those refusals as errors, or as "correct given documents only", with a separate
   expectation per system?
3. **Faithfulness.** When should an LLM judge replace the lexical proxy, and how to avoid a
   model grading itself?
4. **Answer style.** Should the prompt require quoting the clause wording, so fact recall
   measures content rather than style?

**Next milestone:** M11, entity/relation extraction and entity resolution: link mentions in the
documents (products, versions, defined terms) to graph entities, so later retrieval can start
from a resolved policy.

### 2026-12-12/13 — Session 7: Milestone 11 extraction and resolution

**Decisions (learner):** approach C (a rules baseline and an LLM extractor scored on the same
gold); a closed 41-concept vocabulary with an `other` escape into review; synonyms written from
concept names only; the gold and the prompt left unchanged after the results; the review list
ranked, nothing dropped.

**Built**
- Step 1: the scoring harness (strict and any-relation, per relation and concept, products,
  links on administrative clauses, review counts).
- Step 2: the rules extractor and `insuregraph extract --method rules`.
- Step 3: the LLM extractor (schema enums close the vocabulary) and `--method llm`, `--limit`,
  `--out`; `ollama_chat_json` shared with M10.
- Step 4: `insuregraph resolve`: agreement → accepted with IRIs, disagreement → ambiguous,
  single method → low-confidence; proposed concepts get no IRI.
- Step 5: review ranking, `docs/EXTRACTION.md`, this entry, CHANGELOG.

**Findings**
- LLM beats rules on concepts (any-relation F1 0.667 against 0.599) but not on relations: the
  two err in opposite directions (rules under-call `DEFINES`, the LLM over-calls it).
- Common words (`Insured`) dominate the false positives; the gold's `MENTIONS` rule is unwritten.
- Agreement gives only 0.450 precision because the methods share blind spots.
- 59 of 75 ambiguous review items contain the gold answer; 18 of 121 low-confidence ones do.
- 75 of 120 accepted links point at proposed concepts without IRIs.

**Concepts learned**
| Concept | Takeaway |
|---|---|
| Baselines | A transparent rules floor shows what the LLM actually adds |
| Closed vocabulary | Schema enums make out-of-vocabulary output impossible, not just unlikely |
| Strict vs relaxed scoring | Separates "found the concept" from "labelled the relation" |
| Agreement as confidence | Only meaningful when the methods fail independently |
| Annotation guidelines | Unwritten gold rules look like extractor errors |
| Human-in-the-loop review | Ranking makes a long, honest review list workable |

**Next:** open the M11 PR into `dev`; then M12 (semantic linking into the graph), after deciding
the `MENTIONS` guideline and the ontology extension for proposed concepts.

### GPT sync — Milestone 11: entity/relation extraction and resolution (2026-12-13)

Repository: https://github.com/asequitytrading-design/insuregraph (branch `dev`)

**Context since last sync:** M10 built the vector RAG baseline and its evaluation; its main gap
was that documents alone can't resolve a policy to its product and version. M11 links clauses to
concepts and products, resolved to ontology and graph IRIs, as input to graph linking (M12).

**What was built**
- A scoring harness on the M7 gold: 139 clauses, 138 concept links (54 DEFINES, 60 MENTIONS,
  24 EXCLUDES), 175 product links.
- Extractor B: rules (concept-name terms plus hand synonyms; relation from section and cue
  phrases).
- Extractor A: qwen3.5:9b with a JSON schema whose enums are the 41 concepts and 3 relations.
- Resolution: a link is accepted only when both agree; otherwise it goes to a ranked review list.
  Proposed concepts get no IRI.

**Results**
- Concepts, strict F1: rules 0.442, LLM 0.466, accepted 0.419 (precision 0.450).
- Concepts, any-relation F1: rules 0.599, LLM 0.667. Products F1 ≈ 0.98 for all.
- Relations: rules DEFINES recall 0.37, MENTIONS 0.82; LLM DEFINES 0.91, MENTIONS 0.22.
- Review: 75 ambiguous (59 contain the gold answer), 121 low-confidence (18 real).
- LLM cost: 139 calls, ~106k tokens, 205 s, all local. Tests: 430 → 487.

**Concepts I can now explain**
- Rules baselines vs LLM extraction; closed vocabularies with constrained decoding.
- Strict vs relaxed relation scoring; per-relation error analysis.
- Agreement-based confidence and its independence assumption; review queues.

**Decisions made**
- Approach C; closed vocabulary with `other` → review; synonyms from names only; results
  recorded without tuning; review ranked, nothing dropped.

**Where I disagreed with or changed the original plan**
- Kept the gold and the prompt unchanged even after finding the unwritten `MENTIONS` rule, so the
  comparison stays honest; the rule is an open question instead.

**Open questions for GPT**
1. **MENTIONS guideline.** Should a concept be annotated on every occurrence or only when the
   clause says something about it? How do annotation projects usually write this rule?
2. **Relation labelling.** Both methods mislabel DEFINES/MENTIONS in opposite directions. Would
   few-shot examples, a two-step prompt (find concepts, then classify the relation), or a
   classifier per relation be the better next step?
3. **Confidence.** Agreement between correlated methods overstates confidence. What are better
   options without a labelled training set: self-consistency, calibration on a held-out gold?
4. **Proposed concepts.** 23 proposed concepts carry most accepted links. Extend the ontology
   first, or link them in the graph under a staging namespace?

**Next milestone:** M12, semantic linking into the knowledge graph: write accepted clause→concept
and clause→product links into Neo4j with provenance, after the MENTIONS and ontology decisions.

### 2026-12-13 — Session 8: Milestone 12 semantic linking

**Decisions (learner):**
- 1a: ontology 1.2.0 as written: a `doc:` document module (separate namespace, PROV-O reused
  not imported) and the 34 proposed concepts as domain classes under 6 new grouping classes.
- 2a: write down the gold's `MENTIONS` rule (says something *about* the concept); gold links
  unchanged, extractor re-runs deferred to M14.
- 3a: only accepted links enter the graph; review items stay in files.
- `GOVERNED_BY` to policy wordings only; SHACL for links via an RDF export (option a).

**Built**
- 12a: `ontology/changes/v1.2.0-additions.ttl`, 1.1.0 archived, release builder replaces
  `owl:versionInfo`; gold names lose `proposed:` (validator rule); HermiT: consistent.
- 12b: `neo4j link-policies` / `verify-policy-links`: 430 `GOVERNED_BY` from the catalog.
- 12c: `neo4j link-concepts` / `verify-concept-links`: 56 concepts, hierarchy, 120 concept and
  180 product links with run provenance; the acceptance traversal.
- 12d: `rdf links` + `shacl/insuregraph-link-shapes.ttl`; link pack `queries/links` +
  `neo4j golden-links`; docs.
- Fixed the flaky DOCX reproducibility test (pandoc's reference DOCX lacked the fixed date).

**Findings**
- The acceptance traversal works; the graph answers "which definition applies to POL00333?"
  (OwnOccupation, v1), the question M10 had to refuse.
- `GOVERNED_BY` is exact (two independent derivations agree); concept links inherit M11's ~45%
  precision, `MENTIONS` weakest.
- Concepts as classes: annotation properties avoid OWL punning; a first OWL-RL test of that was
  vacuous and was replaced by a structural one.

**Concepts learned**
| Concept | Takeaway |
|---|---|
| Ontology modules | A separate namespace keeps document structure apart from domain meaning |
| Punning vs annotation properties | Linking to a class with an object property makes it an individual too |
| PROV-O reuse | Reuse IRIs without importing; per-link provenance lives on graph edges |
| Derived links | Derive offline, fail on ambiguity, make reloads remove stale edges |
| Layered SHACL | Validate derived links on data ∪ links ∪ ontology, not inside the base shapes |
| Oracle tests | Compare graph answers with an independent computation of the same rows |

**Next:** open the M12 PR into `dev`; then M13, hybrid GraphRAG: resolve the policy and version
in the graph first, then retrieve and generate, scored with the M10 harness.

### GPT sync — Milestone 12: semantic linking into the knowledge graph (2026-12-13)

Repository: https://github.com/asequitytrading-design/insuregraph (branch `dev`)

**Context since last sync:** M11 extracted clause → concept/product links with a rules baseline
and a local LLM, accepted where both agree (120 concept links, ~45% precise against gold) and
put the rest in a review list. M12 puts the links into the knowledge graph.

**What was built**
- Ontology 1.2.0: a `doc:` module (Document, DocumentVersion, Clause, Chunk, ExtractionRun;
  `governedBy`, `appliesTo`; `defines`/`excludes`/`mentions` as annotation properties; PROV-O
  reused) and 40 domain classes (34 concepts + 6 groups such as `Hazard`, `ContractPeriod`).
- `GOVERNED_BY`: each of 430 policies → the wording version in force at its issue date, from the
  catalog; verified against an independent Cypher derivation and 5 gold policies.
- Concept graph: 56 domain classes with `SUBCLASS_OF`; accepted clause links with run
  provenance; the acceptance traversal Customer → Policy → Product → DocumentVersion → Clause →
  Concept.
- Link SHACL on data ∪ links ∪ ontology (conforms, 0/0); a link query pack (6/6).
- Tests: 487 → 538.

**Results**
- "Which disability definition applies to POL00333?" → OwnOccupation from `PW-DIS-OWN@1`; the
  M10 baseline refused this.
- HermiT: ontology consistent. All loads idempotent (second run: 0 created, 0 removed).

**Concepts I can now explain**
- OWL punning and why annotation properties suit text → class links; ontology modules.
- PROV-O reuse; provenance on edges; derived vs extracted links.
- Layered SHACL validation; oracle-based graph tests.

**Decisions made**
- Ontology extension as one reviewed change file, backed up and approved (1a).
- Accepted links only (3a); `GOVERNED_BY` from the catalog, to wordings only.
- MENTIONS guideline documented; re-extraction deferred to M14 (2a).

**Where I disagreed with or changed the original plan**
- A separate `rdf links` command instead of extending `rdf build`, so the M3/M4 outputs stay
  byte-identical.
- Gold concept names changed (`proposed:` dropped) because the ontology now has them; links
  and relations did not change.

**Open questions for GPT**
1. **Using noisy links in GraphRAG.** With ~45%-precise `MENTIONS` edges, should M13 use only
   `DEFINES`/`EXCLUDES` for expansion, weight by relation, or re-rank with the LLM?
2. **Annotation properties vs reified links.** Is a `doc:ConceptLink` node (with PROV-O on it)
   better than annotation properties once the links are exported to RDF?
3. **Grouping classes.** Are `Hazard` and `MedicalCondition` sensible top-level classes, or
   should they align with an external vocabulary (e.g. FIBO, ACORD)?

**Next milestone:** M13, hybrid GraphRAG: resolve policy → governing wording in the graph,
expand through concepts, then retrieve and generate; compare with the M10 baseline on the same
golden set.

### 2026-12-13 — Session 9: Milestone 13 hybrid GraphRAG

**Decisions (learner):**
- 1a: GQ-001…007 (one customer or policy) answerable from the graph, scored by oracle facts;
  GQ-008…014 (portfolio-wide) still abstain; baseline re-scored under the same expectations.
- 2a: concept links only `DEFINES`/`EXCLUDES`, and only when the question names the relation.
- 3a: no anchor → vector fallback, recorded as such.
- Results recorded without tuning; the failure modes go to M14 (ADR-0003).
- Plan: GPT syncs for M1–M14 are logged here and sent together later; after M14, a reasoning
  session, then one learning document on RAG vs GraphRAG.

**Built**
- 13a: `rag/entities.py` (rules, lexicon from the graph), `rag/graph_context.py` (facts with
  paths, scope, version diff); `insuregraph rag context`.
- 13b: `rag/hybrid.py` (scope → exact cosine in Neo4j, relation pins, fallback);
  `eval retrieval --system hybrid` → `reports/retrieval_eval_hybrid.md`.
- 13c: `rag/hybrid_answer.py`, hybrid prompt, `expectations="graph"`;
  `eval answers --system hybrid` → `reports/answer_eval_hybrid.md` (paths + chunks per answer).
- 13d: `docs/GRAPHRAG.md`, ADR-0003, docs.

**Results**
| | Baseline | Hybrid |
|---|---:|---:|
| Retrieval recall@5 / MRR (strict) | 0.381 / 0.214 | 0.952 / 0.905 |
| Abstention accuracy | 0.409 | 0.955 |
| Answered / false abstain / unsupported | 1 / 13 / 0 | 13 / 1 / 0 |
| Citation recall strict | 0.667 | 0.952 |
| Invented citations | 0 | 0 |
| Prompt tokens | 12,215 | 18,917 |

**Findings**
- Embeddings live in Neo4j (node property + native vector index), so traversal and vector
  scoring run in one query: "filter, then rank" is one Cypher statement.
- The version problem disappears once the policy is resolved: GQ-016 #2 went from rank 13 (wrong
  version) to 1.
- Blind concept pins would hurt: `DEFINES WaitingPeriod` → 2.3, but the answer is in 4.1.
- New failure modes: citation format drift with a richer prompt (fixed in the prompt); a
  negative fact ("has no claims") read as missing evidence (GQ-005); terse answers that the
  phrase-based fact recall undercounts; GQ-016 answered with the clause title only, although both
  gold facts were verbatim in the cited clause (M14 corrected an earlier "gold error" reading).

**Concepts learned**
| Concept | Takeaway |
|---|---|
| Query-time entity resolution | Anchor the question in the graph before retrieving |
| Neighbourhood GraphRAG | Facts around an entity, each with a citable path |
| Filter, then rank | Restrict by graph, then score exactly; ANN is for large sets |
| Graph pins vs similarity | Use links only when the question names the relation |
| Like-for-like evaluation | Change only the evidence; same model, settings, expectations, run |
| Negative facts | "There are none" is an answer, not missing evidence |

**Next:** M14: per-category comparison and regression analysis; authorisation before
retrieval, temporal status, error handling, logging, configuration and security review.

### GPT sync — Milestone 13: hybrid GraphRAG (2026-12-13)

Repository: https://github.com/asequitytrading-design/insuregraph (branch `dev`)

**Context since last sync:** M12 linked policies to the wording version in force
(`GOVERNED_BY`, exact) and clauses to ontology concepts (accepted M11 links, ~45% precise).
M13 uses the graph at query time and compares with the M10 vector baseline.

**What was built**
- Rule-based entity resolution (IDs, product names or unique types, document kind + product,
  versions); ambiguity reported, never guessed.
- Graph context: numbered facts with their Cypher paths, the versions in scope, and version
  diffs from `SUPERSEDES` edges. Customer data minimised to ID and name.
- Hybrid retrieval: chunks of the scoped versions ranked by exact cosine in Neo4j (embeddings
  are node properties); `DEFINES`/`EXCLUDES` pins only when the question names the relation;
  otherwise the baseline.
- Same model and settings as M10; graph facts as citable evidence; one-run comparison reports
  with paths and chunks for every answer. Tests: 538 → 580.

**Results:** abstention accuracy 0.409 → 0.955; retrieval recall@5 0.381 → 0.952; citation recall
0.667 → 0.952; 0 unsupported answers and 0 invented citations for both; prompt tokens +55%.

**Concepts I can now explain**
- Why vector RAG cannot answer version-specific questions, and how a graph anchor fixes it.
- Filter-then-rank vs approximate nearest neighbours; one store for graph and vectors.
- Like-for-like evaluation; why phrase-based fact recall undercounts terse answers.

**Decisions made**
- 1a/2a/3a (above); rules instead of an LLM for entity resolution; threshold only without
  graph facts; no tuning against the results.

**Where I disagreed with or changed the original plan**
- The spec's "combine graph evidence with vector chunks" became "the graph decides the scope,
  vectors rank inside it". A union of both lists would have let the wrong version back in.
- A prompt fix for citation format instead of a lenient parser or a schema enum, to keep the
  comparison like-for-like.

**Open questions for GPT**
1. **Negative facts.** How do production GraphRAG systems stop a model from treating "no
   records" as "no evidence"? A prompt rule, a typed "empty result" fact, or a template answer?
2. **Fact recall vs an LLM judge.** Is an LLM-as-judge worth its own bias for 22 cases, or should
   the gold facts be reviewed? (M14 note: the suspected GQ-016 gold error was not one; the
   phrase is verbatim in the clause, and the model left it out.)
3. **Text2Cypher.** For portfolio questions (GQ-008…014), is generated Cypher with a read-only
   guard and a query allow-list a reasonable next step, or should those stay out of a RAG system?
4. **Schema-constrained citations.** Is an `enum` of given keys good practice, or does it hide
   model weaknesses that the evaluation should see?

**Next milestone:** M14: comparison per category, regressions, hardening (authorisation before
retrieval, temporal status, errors, logging, configuration, security review).

### 2026-12-13 — Session 10: Milestone 14 comparison, evaluation and hardening

**Decisions (learner):**
- 1a: principals customer and staff; customers see their own policies with those policies'
  claims and beneficiaries; documents public; not authorised = not found; GQ-020 with 2 cases.
- 2a: hybrid v2 as a third system; v1 unchanged.
- 3a: answers reviewed by the learner; Claude may propose verdicts marked `PROVISIONAL`.
- 4a: no M11 extraction re-run (future work).
- Verdict standard: an item asked for that is only in the citations is `partly` (GQ-003,
  GQ-017).
- Kept the "modified own-occupation" gold fact: it is verbatim in clause 2.1 (M13 note corrected).

**Built**
- 14a: comparison framework and report; 14a-2: hybrid-v2; 14b: authorisation before retrieval,
  GQ-020, leak checker; 14c: dated status, service errors, request log, settings, `rag ask`;
  14d: security review, limitations, ADR-0004, docs.

**Results (final run, 2 runs, 24 cases)**
| | baseline | hybrid | hybrid-v2 |
|---|---:|---:|---:|
| Right outcome | 10 | 23 | 24 |
| Regressions vs baseline | — | 0 | 0 |
| Leaks | 0 | 0 | 0 |
| Stable | 24 | 23 | 24 |
| Review: correct / partly / wrong | — | 8 / 4 / 2 | 13 / 2 / 0 |

21 of 30 verdicts are still provisional (to confirm).

**Findings**
- A prompt rule on a 9b model is probabilistic: GQ-016 gave the full definition in one run and
  the title in the next. One run would have told either story.
- Temperature 0 and a fixed seed are not bit-deterministic on Ollama on an Apple GPU, and
  stability varied between sessions.
- The leak checker's first "leak" was a shared name. IDs identify people; names do not.
- A stopped Neo4j cost ~30 s of driver retries before any error: fail fast at connect.
- Phrase-based fact recall (0.33) and human review (`correct`) disagree on paraphrased
  answers. The metric is the cheap signal, the review is the reference.
- Invented citations are measured in the evaluation but not blocked at runtime (open control).

**Concepts learned**
| Concept | Takeaway |
|---|---|
| Authorisation before retrieval | Put the rule in the query; what is not read cannot leak |
| Existence disclosure | "Not authorised" must look like "not found" |
| Independent checker | Verify access with data the enforcing code does not use |
| Repeatability | Run twice; a single run hides instability |
| Regression analysis | Compare case by case, attribute each change to one variable |
| Temporal facts | A status is true *on a date*; say which |
| Privacy-safe logging | Allow-list counts and outcomes; never log text |
| Threat model | Threat → control → evidence → residual risk |

**Next:** confirm the provisional verdicts; commit and PR when asked; then the reasoning session
with Claude and GPT, then the single RAG vs GraphRAG learning document.

### GPT sync — Milestone 14: comparison, evaluation and hardening (2026-12-13)

Repository: https://github.com/asequitytrading-design/insuregraph (branch `dev`)

**Context since last sync:** M13 built hybrid GraphRAG (graph facts with paths, version-scoped
retrieval) and beat the vector baseline in one run, with failure modes left untuned. M14 makes
the comparison repeatable and hardens the question path.

**What was built**
- A comparison command that runs baseline, hybrid and hybrid-v2 on 24 cases N times. The
  report has an inputs fingerprint (commit, model digests, graph counts, settings), a
  repeatability table, per-category results, case-by-case improvements and regressions for
  three pairs, and a learner-review table tied to each answer's hash.
- hybrid-v2: v1 plus two prompt rules (negative facts, supporting detail) and a diff-fact filter.
- Authorisation before retrieval: a customer/staff principal, an access predicate inside every
  policy-scoped Cypher query, "not found" for both missing and forbidden records, no default
  principal; GQ-020; a leak checker built from the CSVs.
- Status facts dated to the data snapshot; exit code 3 and a one-line message when Neo4j or
  Ollama is down (fail-fast connect); one allow-listed JSON log line per request; retrieval
  settings in `.env`; a `rag ask` command.
- A security review (14 threats, with control, evidence and residual risk). Tests: 580 → 623.

**Results:** hybrid-v2 24/24 right outcomes vs baseline 10/24; 0 regressions, 0 leaks, 0
invented citations; 24/24 stable over 2 runs. Human review (partly provisional): hybrid-v2 13
correct, 2 partly, 0 wrong; hybrid v1 8 / 4 / 2.

**Concepts I can now explain**
- Why access control belongs in the retrieval query, not in the prompt or a post-filter.
- Why one evaluation run is not enough with a local LLM, and how to measure stability.
- Attributing a change to one variable (v2 vs v1, not just v2 vs baseline).
- Why phrase-based metrics and human review disagree, and which is the reference.
- Threat modelling a RAG system: trust boundaries, existence disclosure, log privacy.

**Decisions made:** ADR-0004 (1a/2a/3a/4a, hardening choices).

**Where I disagreed with or changed the original plan**
- I asked to remove a gold fact as "interpretive". Checking the source showed it is verbatim in
  the clause; the M13 note was wrong, and the gold stayed.
- The spec's "temporal status handling" became dated facts rather than a time-travel model: the
  data holds one status per record, so the honest fix is to say on which date it is true.

**Open questions for GPT**
1. **Identity:** in a real deployment, where should the principal come from (an API gateway
   token, a session), and how is it passed to the retrieval layer without being forgeable?
2. **Database-level access control:** is Neo4j's fine-grained access (property and label
   privileges) a better control than a Cypher predicate, or a complement to it?
3. **Non-determinism:** how do teams evaluate local LLMs that aren't bit-reproducible? More runs
   with confidence intervals, or a different backend?
4. **Held-out evaluation:** v2's rules were written after seeing the failures. How large should a
   held-out set be before those gains can be trusted?
5. **Runtime citation checks:** drop unknown citations, fail the answer, or retry?

**Next milestone:** none planned in the spec. Next is a reasoning session, then one learning
document on RAG vs GraphRAG.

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
