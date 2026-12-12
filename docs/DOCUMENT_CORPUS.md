# Synthetic Document Corpus

Milestone 7. The unstructured half of InsureGraph (HANDOVER_SPEC §6a): fictional insurance
documents, authored as structured Markdown so that every later step (parsing, chunking,
extraction, linking, GraphRAG) can be scored against **known answers**.

Decisions (2026-12-12, learner):
- effective dates live in a corpus catalog (ADR-0002);
- the toolchain is **pandoc + LibreOffice** (already installed, free; no new Python packages);
- the corpus is focused and driven by the golden questions.

```mermaid
flowchart LR
  SRC["corpus/source/*.md<br/>clause IDs, versions"] --> VAL["insuregraph corpus validate<br/>(pandoc JSON AST)"]
  CAT["corpus/catalog.csv<br/>effective dates"] --> VAL
  GOLD["corpus/gold/*.csv<br/>clause→concept, clause→product"] --> VAL
  DATA["data/raw/policies.csv<br/>issue dates"] --> VAL
  SRC --> REN["M7c: render HTML / DOCX / PDF<br/>(gold stripped)"]
  REN --> M8["M8: parse and score<br/>against the source"]
```

## 1. Ground truth by construction

The authored Markdown is the truth. The rendered files are only *views* of it.
- **Every sentence sits inside a clause** with a stable ID (`PW-DIS-OWN-4.1`). This is the
  provenance unit that chunks, extracted facts and answer citations will point to.
- **Clause IDs are stable across versions.** v2 of `PW-DIS-OWN-4.1` changes 90 days to 60
  days, but keeps the ID. That makes version diffs (GQ-018) a comparison of text under equal
  IDs.
- **Gold annotations live in separate files** and are never rendered, so a parser cannot read
  the answers.
- **Concepts are honest.** Gold concepts are ontology classes (`OwnOccupation`) or
  `proposed:<Name>` for concepts the ontology lacks, and a proposed name must not already
  exist. This is the M2 mapping rule applied to documents. The proposed concepts are the
  input to a later ontology extension (with backup and approval).

## 2. Effective dates and version-aware linking (ADR-0002)

A policy is governed by the wording version in force on its issue date. `catalog.csv` holds
`effective_from`/`effective_to` per document version. The validator checks that versions of a
document are contiguous and do not overlap. It also checks that **every policy of a product
with a wording falls in exactly one version**:

```
coverage PR_DIS_OWN: PW-DIS-OWN v1=29, PW-DIS-OWN v2=37
```

## 3. Planned corpus (focused, driven by the golden questions)

| doc_id | Type | Products | Versions | Drives | Status |
|---|---|---|---|---|---|
| `DD` | disability_definitions | PR_DIS_OWN, PR_DIS_ANY | 1 | GQ-015, GQ-016 | ✅ M7a |
| `PW-DIS-OWN` | policy_wording | PR_DIS_OWN | 1, 2 (2022-01-01) | GQ-016, GQ-017 | ✅ M7a |
| `PW-DIS-ANY` | policy_wording | PR_DIS_ANY | 1 | similar-but-different to own-occupation | M7b |
| `PW-CI-PLUS` | policy_wording | PR_CI_PLUS | 1, 2 (2022-01-01; exclusions change) | GQ-018 | M7b |
| `PW-TERM20`, `PW-TERM30`, `PW-WHOLE` | policy_wording | one each | 1 | coverage of every product | M7b |
| `CG` | claim_guidelines | all six | 1 | claims process, cross-references | M7b |
| `BR-DIS-OWN`, `BR-CI-PLUS` | brochure | one each | 1 | marketing text that paraphrases the wording | M7b |

About 13 document versions and 150 clauses in total.

**What the first three documents deliberately contain:**
- a **similar-but-different** definition: v1 of `PW-DIS-OWN-2.1` is *modified* own occupation
  ("and are not working in any occupation"); v2 is *pure* own occupation ("even if they are
  working in another occupation");
- a **version change of a number**: waiting period 90 → 60 days (`4.1`); benefit schedule
  60% → 65%, maximum INR 2,00,000 → 2,50,000, to age 60 → 65 (`3.2`, a table);
- a **clause new in v2**: `3.4` Rehabilitation support;
- **cross-references** within the document (`clause 4.1`) and across documents (`DD clause 2.1`).

## 4. Steps

| Step | Contents | Status |
|---|---|---|
| M7a | ADR-0002, format, catalog, validator, `DD` + `PW-DIS-OWN` v1/v2, their gold annotations | ✅ |
| M7b | Remaining documents (table above) and their gold annotations | next |
| M7c | Render to HTML/DOCX/PDF with pandoc + LibreOffice; gold attributes stripped; render manifest | |
| M7d | Gold completeness review, golden questions GQ-015…019 bound to clause IDs, M7 GPT sync | |
