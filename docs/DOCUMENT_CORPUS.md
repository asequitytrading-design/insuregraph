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
  exist. This is the M2 mapping rule applied to documents. The 34 proposed concepts were added
  to the ontology in 1.2.0 (M12a), so the gold now uses plain class names.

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
| `PW-DIS-ANY` | policy_wording | PR_DIS_ANY | 1 | similar-but-different to own-occupation | ✅ M7b |
| `PW-CI-PLUS` | policy_wording | PR_CI_PLUS | 1, 2 (2022-01-01; exclusions change) | GQ-018 | ✅ M7b |
| `PW-TERM20`, `PW-TERM30`, `PW-WHOLE` | policy_wording | one each | 1 | coverage of every product | ✅ M7b |
| `CG` | claim_guidelines | all six | 1 | claims process, cross-references | ✅ M7b |
| `BR-DIS-OWN`, `BR-CI-PLUS` | brochure | one each (from 2022-01-01) | 1 | marketing text that paraphrases the v2 wording | ✅ M7b |

Result: **12 document versions, 139 clauses**, 110 gold clause→concept links and 55 gold
clause→product links. Every product has a wording, and all 430 policies map to exactly one
wording version.

**What the first three documents deliberately contain:**
- a **similar-but-different** definition: v1 of `PW-DIS-OWN-2.1` is *modified* own occupation
  ("and are not working in any occupation"); v2 is *pure* own occupation ("even if they are
  working in another occupation");
- a **version change of a number**: waiting period 90 → 60 days (`4.1`); benefit schedule
  60% → 65%, maximum INR 2,00,000 → 2,50,000, to age 60 → 65 (`3.2`, a table);
- a **clause new in v2**: `3.4` Rehabilitation support;
- **cross-references** within the document (`clause 4.1`) and across documents (`DD clause 2.1`).

### Traps built in on purpose (M7b)

| Trap | Where | What a good system must do |
|---|---|---|
| Version change of an exclusion | `PW-CI-PLUS-5.2` (48 → 36 months), `5.4` narrowed, `5.5` new in v2 | GQ-018: report exactly these three |
| Near-duplicate products | `PW-DIS-OWN` vs `PW-DIS-ANY` (definition, 90 vs 180 days, 60% vs 50%); `PW-TERM20` vs `PW-TERM30` (20 vs 30 years; terminal illness only in Term 30) | retrieve the policy's own product, not a look-alike |
| Brochure paraphrases v2 | `BR-DIS-OWN` says "60-day waiting period" | for a 2019 policy, answer 90 days from wording v1; the brochure says the wording prevails |
| Shared document | `CG` covers all six products, with clause-level product links | link `CG-3.x` only to PR_CI_PLUS, and `CG-4.x` only to the disability products |
| Structured link in text | `CG-2.2` lists the five claim statuses used in `claims.csv` | later: link document concepts to structured values |

## 4. Steps

| Step | Contents | Status |
|---|---|---|
| M7a | ADR-0002, format, catalog, validator, `DD` + `PW-DIS-OWN` v1/v2, their gold annotations | ✅ |
| M7b | Remaining documents (table above) and their gold annotations | ✅ |
| M7c | Render to HTML/DOCX/PDF with pandoc + LibreOffice; gold attributes stripped; render manifest | ✅ |
| M7d | Gold completeness review, golden questions GQ-015…019 bound to clause IDs, M7 GPT sync | ✅ |

## 5. Rendering (M7c)

`insuregraph corpus render [--formats html docx pdf] [--out build/corpus]` validates the corpus
first and refuses to render an invalid one.

```
source .md ──pandoc + strip-ground-truth.lua──▶ .html
           ──pandoc + strip-ground-truth.lua──▶ .docx ──LibreOffice──▶ .pdf
```

| Concern | How it is handled |
|---|---|
| **Ground truth must not leak** | `corpus/render/strip-ground-truth.lua` unwraps clause divs and drops header IDs. It turns `#clause-id` links into their visible text ("DD clause 2.1"), and removes machine-only front matter (no DOCX custom properties). Tests scan HTML and DOCX for clause-ID strings and internal links. A mutation that keeps links is caught. |
| **Real documents show their version** | The filter adds a visible control line: *PW-DIS-OWN · Version 2 · Effective from 1 January 2022*. Parsers must read the version from the text. |
| **Ruled tables (M8)** | pandoc's default DOCX tables have no borders, so PDF tables would have no ruling lines and line-based PDF table detection would find nothing. The renderer derives a reference DOCX from pandoc's default and adds single-line borders to its `Table` style. |
| **Reproducibility** | `SOURCE_DATE_EPOCH` is fixed at 2026-12-31, so HTML and DOCX are byte-identical across runs (tested). LibreOffice stamps PDFs with a creation time and ID, so PDF bytes differ per run. The Markdown source is the ground truth, not the PDF. |
| **LibreOffice already running** | Each run uses a private, temporary LibreOffice profile; a shared profile would be locked by an open LibreOffice window. |
| **Provenance** | `build/corpus/manifest.json` holds source checksum, catalog dates, tool versions, filter checksum, and every output's checksum, size and (for PDF) page count. |

Rendered files are **build outputs** (`build/`, git-ignored). Run the command again to recreate
them. The run takes about 13 s for 12 document versions, mostly LibreOffice.

**Seen in the first PDF:** the lead sentence of `PW-DIS-OWN` clause 3.2 falls at the bottom of
page 1, while its benefit table is on page 2. Clauses can span page breaks, so M8's page
provenance must allow a *range* of pages per clause.

## 6. Gold completeness and document golden questions (M7d)

**Completeness rule (enforced):** every clause has at least one concept link, **or** is listed in
`gold/unannotated.csv` with a reason, never both. The review found 25 clauses that needed a
link (28 rows): defined terms such as monthly income, entry age and revival, benefit clauses, and
evidence clauses. 22 clauses are administrative and listed with reasons ("The contract",
fictional-document notices, brochure "this is a summary").

**Relation guideline** (written down in M12a, learner decision 2026-12-13; it describes the
existing gold, which did not change):

| Relation | Annotate when the clause… | Not when |
|---|---|---|
| `DEFINES` | states what the concept means or how it is determined | it only uses the term |
| `EXCLUDES` | removes cover for the concept | it limits cover in another way |
| `MENTIONS` | **says something about the concept** (a rule, an amount, a step that concerns it) | the word only occurs in passing, e.g. "the insured person" as the subject of a sentence about something else |

So `Insured` is linked in 8 clauses although "insured person" occurs in 39. M11 measured both
extractors before this rule was written, which is why common words dominate their false
positives (`docs/EXTRACTION.md` §5).

Gold now has **138 clause→concept links** (54 `DEFINES`, 60 `MENTIONS`, 24 `EXCLUDES`). They
used 7 ontology classes and **34 `proposed:` concepts**. These became ontology classes in 1.2.0
(M12a, `docs/ONTOLOGY_MAPPING.md` §8b), and the gold dropped the prefix:

> BenefitSchedule, Bonus, ClaimStatus, CongenitalCondition, CoveredCondition, CriticalIllness,
> DeathBenefit, EarlyStageCancer, EntryAge, GracePeriod, HazardousActivity, Injury,
> LumpSumBenefit, MaterialAndSubstantialDuties, MentalHealthCondition, MonthlyBenefit,
> MonthlyIncome, PartialDisability, PolicyTerm, PreExistingCondition,
> ReasonablySuitedOccupation, RecurringDisability, RehabilitationBenefit, Revival, SelfInjury,
> Sickness, SubstanceMisuse, Suicide, SurrenderValue, SurvivalPeriod, TerminalIllnessBenefit,
> TotalDisability, WaitingPeriod, WarRisk

**Document golden questions** (`gold/document_questions.json`, 5 questions, 8 cases):

| ID | Case | Policy | Gold evidence | Gold facts |
|---|---|---|---|---|
| GQ-015 | own-occupation evidence | — | DD-2.1; PW-DIS-OWN-2.1 v1 and v2 | definition; "not working…" vs "even if working…" |
| GQ-016 | issued 2017-02-17 | POL00333 | PW-DIS-OWN-2.1 **v1** | modified own occupation |
| GQ-016 | issued 2022-01-25 | POL00199 | PW-DIS-OWN-2.1 **v2** | pure own occupation |
| GQ-017 | own occupation, 2017 | POL00255 | PW-DIS-OWN-4.1 v1 | **90 days** (the brochure's 60 days does not apply) |
| GQ-017 | any occupation, 2022 | POL00036 | PW-DIS-ANY-4.1 v1 | 180 days |
| GQ-017 | critical illness, 2022 | POL00242 | PW-CI-PLUS-2.3 v2 | 90 days |
| GQ-018 | exclusions v1 → v2 | — | PW-CI-PLUS-5.2 (v1, v2), 5.4 (v1, v2), 5.5 (v2) | 48 → 36 months; narrowed; added |
| GQ-019 | dental limit, Whole Life | — | none: **abstain** | "dental", "annual limit" appear nowhere |

Checks in `insuregraph corpus validate`:
- every fact appears literally in a cited clause;
- every cited policy wording is the version **in force on the policy's issue date**;
- an abstention case cites nothing, and its absent terms really are absent.

Tests break each rule once, including the brochure-style mistake of citing v2 for a 2017
policy.
