# Extraction and Resolution (Milestone 11)

Milestone 11 links the clauses of the document corpus to **concepts** (what a clause defines,
excludes or mentions) and to **products**, then resolves those links to ontology and graph
IRIs. Every link is measured against the M7 gold annotations, and anything uncertain goes to a
review list instead of the graph.

```mermaid
flowchart LR
  C["corpus: 139 clauses<br/>(section, title, body)"] --> R["rules extractor (B)"]
  C --> L["LLM extractor (A)<br/>qwen3.5:9b, closed vocabulary"]
  R --> RJ["build/extraction/rules.json"]
  L --> LJ["build/extraction/llm.json"]
  RJ --> RES["resolve: agreement → accepted,<br/>disagreement → review"]
  LJ --> RES
  RES --> IRI["ontology class IRIs<br/>product graph nodes"]
  RES --> REV["review list<br/>ambiguous · low_confidence · other"]
  G["corpus/gold/*.csv"] -.scores.-> R & L & RES
```

## 1. Decisions (learner)

| Decision | Choice | Why |
|---|---|---|
| Approach | **C**: a rules baseline (B) and an LLM extractor (A), both scored on the same gold | The rules are the floor the LLM has to beat; the difference is the lesson |
| Vocabulary | **Closed**: the 41 gold concepts (7 ontology classes, 34 `proposed:`) plus an `other` escape into review | Scores are comparable, and the model can't invent concept names |
| Synonyms | Hand-written from the 41 **names only**, never from the gold links | Writing them from the answers would leak the gold into the baseline |
| Uncertainty | No silent best guess: ambiguous or single-method links go to review | Project rule |
| Review list | **Ranked, nothing dropped** (2026-12-13): ambiguous first, then low-confidence grouped by concept | A reviewer can dismiss "Insured × 27" in one pass without losing the 18 real links |
| Gold and prompt | Not changed after seeing the results | Tuning either to this run would make the comparison dishonest |

## 2. The gold and how it is scored (`insuregraph.evaluation.extraction`)

- 139 clauses, 22 of them administrative (no concepts on purpose).
- 138 clause→concept links: 54 `DEFINES`, 60 `MENTIONS`, 24 `EXCLUDES`.
- 175 clause→product links: 55 explicit, plus 120 implied because a single-product document
  applies to its product. 19 clauses sit in the two shared documents (`DD`, `CG`).
- **Strict** scoring matches (clause, concept, relation); **any-relation** matches (clause,
  concept). Precision is undefined (`—`), not zero, when nothing is predicted.
- Links predicted on administrative clauses and concepts outside the vocabulary are counted.

The extractors see only what a reader sees (`insuregraph.extraction.clauses`): document type,
the document's products (catalog), section title, clause title and body. Never the gold.

## 3. Extractor B: rules (`insuregraph.extraction.rules`)

- **Terms:** each concept name split into words (`PreExistingCondition` → "pre existing
  condition") plus `SYNONYMS`. Matching ignores case, hyphens and plurals and keeps word
  boundaries.
- **Relation:** a concept in the clause **title** is `EXCLUDES` (exclusions section or "we do
  not pay"), else `DEFINES` (definitions section or "means"), else `MENTIONS`. A concept found
  only in the body is `MENTIONS`.
- **Products:** the catalog product for single-product documents; in shared documents the
  products named in the clause, then product-family words, then all of the document's products.
- Deterministic, about one second, no review items.

## 4. Extractor A: LLM (`insuregraph.extraction.llm`)

- One call per clause to `qwen3.5:9b` through local Ollama (temperature 0, fixed seed, thinking
  off), sharing `ollama_chat_json` with M10's answer generation.
- The JSON schema's **enums are the vocabulary and the three relations**, so the model cannot
  write anything else. A concept it thinks is missing goes in `other` and becomes a review item.
- The relations are defined by their plain meaning in the prompt, not tuned against the gold.
- Products follow the same rules as extractor B, so the two are comparable.
- Off-schema output stops the run with the clause key and the raw output.

## 5. Results (recorded as is)

```bash
insuregraph extract --method rules --report reports/extraction_rules.md --out build/extraction/rules.json
insuregraph extract --method llm   --report reports/extraction_llm.md   --out build/extraction/llm.json
insuregraph resolve --out build/extraction/resolved.json --report reports/extraction_resolved.md
```

| | Rules (B) | LLM (A) | Resolved (accepted only) |
|---|---:|---:|---:|
| Concepts, strict P / R / F1 | 0.329 / 0.674 / 0.442 | 0.372 / 0.623 / 0.466 | 0.450 / 0.391 / 0.419 |
| Concepts, any relation P / R / F1 | 0.445 / 0.913 / 0.599 | 0.535 / 0.884 / 0.667 | 0.467 / 0.406 / 0.434 |
| Products F1 (shared documents) | 0.983 (0.948) | 0.986 (0.957) | 0.986 |
| Links on administrative clauses | 13 | 0 | — |
| Review items | 0 | 0 | 197 |
| Cost | ~1 s | 205 s, 139 calls, ~106k tokens | ~1 s |

**By relation (strict recall):**

| Relation | Rules | LLM |
|---|---:|---:|
| `DEFINES` (54) | 0.370 | 0.907 |
| `EXCLUDES` (24) | 1.000 | 1.000 |
| `MENTIONS` (60) | 0.817 | 0.217 |

**Resolution:** 120 concept links accepted (both methods agree exactly); 45 resolve to 6
ontology classes, 75 to 23 `proposed:` concepts with **no IRI yet**. 180 product links resolve
to graph nodes. Review: 75 ambiguous, 121 low-confidence, 1 product.

| Review kind | Items | Concept in gold | Gold relation offered |
|---|---:|---:|---:|
| ambiguous | 75 | 59 | 59 |
| low_confidence | 121 | 18 | 12 |

### What the numbers say

1. **The LLM finds concepts better, but labels relations no better.** Any-relation F1 0.667
   against 0.599, and no links on administrative clauses. The strict gain is small (0.466 against
   0.442) because the methods fail in **opposite directions**: rules miss definitions outside a
   "Definitions" section (30 gold `DEFINES` labelled `MENTIONS`), while the LLM calls almost
   anything explanatory a definition (35 gold `MENTIONS` labelled `DEFINES`).
2. **Most "extras" are common words.** `Insured` tops both lists (48 rules, 30 LLM). "insured
   person" appears in 39 clauses but the gold links `Insured` to 8. See open question 1.
3. **Agreement is not independence.** Accepted links reach only 0.450 precision because both
   methods fire on the same common words. Confidence here is agreement, not probability.
4. **Ambiguous items are cheap to review.** In 59 of 75 the concept is right and the gold relation
   is one of the two offered. If a reviewer resolved those, strict recall would rise from 0.39 to
   about 0.82 (113 of 138).
5. **Low-confidence items are mostly noise:** 18 of 121 real, dominated by `Insured` (27),
   `DisabilityDefinition` (19), `Claim` (13) and `Policyholder` (12). Ranking them by concept
   makes that visible.
6. **The vocabulary escape was never used.** The LLM put nothing in `other`. Either the 41
   concepts cover the corpus or the 9b model doesn't use the escape; this run can't tell.
7. **The ontology is the bottleneck for linking.** 75 of 120 accepted links point at proposed
   concepts, which cannot become graph edges with real IRIs until the ontology extension is
   approved (M2 rule: no invented IRIs).

## 6. Open questions and known issues

1. **Gold guideline for `MENTIONS` (decided in M12a: document the existing rule; the guideline is
   in `docs/DOCUMENT_CORPUS.md` §6; re-running the extractors with it is deferred to M14).** The gold appears to link a concept as `MENTIONS`
   only when the clause says something *about* it, not every time the word occurs. That rule is
   not written down, so neither extractor was told it. Decide whether to document the rule (and
   re-check the gold against it) or to annotate every mention; then re-run both extractors.
2. **Proposed concepts.** 23 accepted proposed concepts are input to the ontology extension
   (with backup and approval), before M12 writes links into the graph.
3. **Fixed in M12a: the flaky test.** It was `test_html_and_docx_are_byte_reproducible`.
   pandoc's reference DOCX was built without `SOURCE_DATE_EPOCH`, so its zip parts carried the
   current time into every DOCX; two renders that straddled a 2-second zip-timestamp boundary
   differed. A regression test pins the date; 650 repeated renders then matched.
