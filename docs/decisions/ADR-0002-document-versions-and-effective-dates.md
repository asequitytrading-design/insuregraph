# ADR-0002: Document versions and effective dates

- **Status:** Accepted (2026-12-12, learner)
- **Context milestone:** M7 — synthetic document corpus
- **Related:** HANDOVER_SPEC §6a ("version-aware linking"), golden questions GQ-016 to GQ-018

## Context

A policy is governed by the wording **in force on its issue date**. If wording v2 changed the
own-occupation definition in 2022, a policy issued in 2019 is still governed by v1. Answering
"which definition applies to POL00xyz?" (GQ-016) therefore needs:

1. versioned documents with `effective_from` / `effective_to` dates; and
2. a link from each product to its documents.

Dataset 1.1.0 has neither. Products have no dates, and every product has policies issued
between 2017-01-05 and 2026-12-22.

## Decision

1. **Effective dates live in a corpus catalog, `corpus/catalog.csv`, not in the structured
   dataset.** It has one row per document version:

   | Column | Meaning |
   |---|---|
   | `doc_id` | Stable document ID, e.g. `PW-DIS-OWN` (policy wording, own-occupation disability) |
   | `version` | Integer, starting at 1 |
   | `doc_type` | `policy_wording` · `disability_definitions` · `claim_guidelines` · `brochure` |
   | `title` | Human title (clearly fictional) |
   | `products` | `\|`-separated product IDs the document applies to |
   | `effective_from` | ISO date, inclusive |
   | `effective_to` | ISO date, inclusive; empty = still in force |
   | `source` | Path of the authored Markdown source |

2. **A version is in force on date *d* if `effective_from ≤ d ≤ effective_to`** (or
   `effective_to` is empty). For each `doc_id`, versions must not overlap and must not leave a
   gap: the next version starts the day after the previous one ends.

3. **Coverage rule:** for every product that has a `policy_wording`, every policy issue date in
   the dataset must fall in **exactly one** wording version. This is checked against
   `data/raw/policies.csv`.

4. **First version boundary: 2022-01-01.** Versioned wordings run v1 from 2017-01-01 to
   2021-12-31, and v2 from 2022-01-01 with no end date. This splits each product's policies
   roughly in half (for example, PR_DIS_OWN: 29 before, 37 after), so version-aware questions
   have real work to do.

5. The structured dataset stays at **1.1.0**. Products, policies and the Neo4j and RDF graphs
   are unchanged. The catalog is joined to them later (M12) through `products` and
   `issue_date`.

## Alternatives considered

| Alternative | Why not chosen |
|---|---|
| New table `data/raw/document_versions.csv` (dataset 1.2.0) | Would extend the contract, profiling, RDF, SHACL and Neo4j before any document exists; document dates belong to the documents |
| Version and dates as columns on `products.csv` | One row per version breaks `product_id` as a unique key |
| A version number in the file name only, with no dates | Cannot answer "which version was in force on 2019-03-02?" |

## Consequences

- `insuregraph corpus validate` checks the catalog, every source file and the coverage rule.
- The catalog is the ground truth for version-aware linking in M12. `GOVERNED_BY` edges will be
  derived from it, never inferred by a model.
- If a real product launches or is withdrawn, its dates go in the catalog. The structured
  data stays untouched.
