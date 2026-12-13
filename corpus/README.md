# InsureGraph synthetic document corpus

> **Everything in this folder is fictional.** "Example Mutual Assurance" is not a real insurer.
> None of these documents is real policy wording, and none is legal, financial or insurance
> advice. They exist only to test document ingestion and GraphRAG against known answers.

The authored Markdown is the **ground truth**. Rendered PDF, DOCX and HTML files (M7c) are
derived from it, and parsers and extractors are scored against it (M8 onward).

## Layout

| Path | What |
|---|---|
| `catalog.csv` | One row per document version, with effective dates (ADR-0002) |
| `source/<doc_id>/v<version>.md` | Authored source of one document version |
| `gold/clause_concepts.csv` | Gold clause → concept links (`DEFINES` / `MENTIONS`) |
| `gold/clause_products.csv` | Gold clause → product links for documents shared by several products |
| `gold/unannotated.csv` | Clauses deliberately without a concept link, each with a reason |
| `gold/document_questions.json` | GQ-015…GQ-019 bound to evidence clauses, facts and abstention terms |
| `render/strip-ground-truth.lua` | pandoc filter used by `insuregraph corpus render`; outputs go to `build/corpus/` |

Check everything with `insuregraph corpus validate`.

## Source format (pandoc Markdown)

```markdown
---
doc_id: PW-DIS-OWN
version: 2
doc_type: policy_wording
title: "Disability Own Occupation: Policy Wording"
synthetic: true
---

# 2 Definitions {#PW-DIS-OWN-s2}

::: {.clause #PW-DIS-OWN-2.1}
**2.1 Own occupation.** The insured person is disabled if … (see [clause 4.1](#PW-DIS-OWN-4.1)).
:::
```

These rules are checked by the validator:

1. The front matter has `doc_id`, `version`, `doc_type`, `title` and `synthetic: true`, and
   they match the catalog row and the file path.
2. A section is a level-1 heading `# <n> <title> {#<doc_id>-s<n>}`, numbered 1, 2, 3 and so on.
3. A clause is a fenced div `::: {.clause #<doc_id>-<n>.<m>}` inside section *n*. Clauses are
   numbered 1, 2, 3 within the section, and the text starts with `**<n>.<m> <Title>.**`.
4. **All content sits inside clauses.** No paragraph or table lies outside one, so every
   sentence has a clause ID: this is the provenance unit.
5. Cross-references are links to `#<clause-id>`, in this document or another one, and they
   must resolve.
6. A clause ID means the same clause across versions. When v2 changes the text, the ID stays
   the same; a new clause gets a new ID.

## Gold annotations

- `clause_concepts.csv` has the columns `doc_id, version, clause_id, concept, relation`.
  - `concept` is an ontology class (`OwnOccupation`, `WaitingPeriod`), or `proposed:<Name>` for
    a concept the ontology does not have yet. A proposed name must not already exist in the
    ontology. This is the same honesty rule as the M2 mapping. Since ontology 1.2.0 every gold
    concept is a class.
  - `relation` is `DEFINES`, `EXCLUDES` or `MENTIONS`; see the guideline in
    `docs/DOCUMENT_CORPUS.md` §6.
- `clause_products.csv` has the columns `doc_id, version, clause_id, product_id`, and is only
  needed for documents with several products. In a single-product document, every clause
  applies to that product.

These files are kept out of the rendered documents, so a parser cannot read the answers.
