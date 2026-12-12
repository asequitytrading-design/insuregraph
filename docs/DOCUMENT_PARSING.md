# Document Parsing

Milestone 8a. The rendered PDF, DOCX and HTML files (M7c) are parsed back into one
normalised document model, then **scored against the authored source**, which is the ground
truth by construction.

Decisions (2026-12-12, learner):
- **pdfplumber** for PDF (MIT licence; new dependency `pdfplumber>=0.11`);
- **pandoc's readers** for DOCX and HTML (already installed);
- PDF tables are **ruled** (see §3).

```mermaid
flowchart LR
  PDF["*.pdf"] --> RP["pdfplumber reader<br/>fonts, sizes, positions,<br/>ruled tables"]
  DOCX["*.docx"] --> RD["pandoc reader<br/>(JSON AST)"]
  HTML["*.html"] --> RD
  RP --> B["one Block stream<br/>title · control · heading · para(lead) · table"]
  RD --> B
  B --> SEG["segment()<br/>(same for every format)"]
  SEG --> DOC["ParsedDocument<br/>doc_id, version, dates,<br/>sections, clauses, tables, pages"]
  DOC --> SC["score vs authored source"]
  DOC --> J["build/corpus/parsed/*.json<br/>(input to M8b)"]
```

Commands: `insuregraph corpus render`, then
`insuregraph corpus parse [--formats …] [--report reports/document_parsing.md]`.

## 1. Architecture: readers differ, segmentation is shared

Each reader produces the same block stream. One `segment()` function builds sections and
clauses from it, so a difference between formats can only come from a reader. Everything is
recovered from **visible text**, because the rendered files contain no IDs (M7c):
- the document ID, version and effective dates come from the control line;
- sections come from numbered headings;
- clauses come from paragraphs with a bold `n.m Title.` lead;
- the clause ID is rebuilt as `<doc_id>-<n.m>`, the same convention as the source.

## 2. The PDF reader rebuilds structure from typography

| Signal | Meaning |
|---|---|
| Most common font size (12pt) | body text |
| ≥ 1.3 × body (20pt) | section heading |
| ≥ 1.8 × body on page 1 (28pt) | title |
| Italic line containing " · Version " | control line |
| `-Bold` font at the start of a paragraph | clause lead (may wrap onto a second line) |
| Vertical gap > 0.6 × body, or a bold line start | paragraph break |

## 3. Problems met and solved

| Problem | Cause | Fix | Guarded by |
|---|---|---|---|
| **No tables found in PDFs** | pandoc's default DOCX tables have no borders; pdfplumber's line-based detection finds nothing, and its text-based detection treats whole pages as tables | The renderer adds single-line borders to pandoc's `Table` style (real benefit schedules are usually ruled). Borderless tables are a possible harder case later. | `test_reference_docx_rules_the_tables` |
| **Table split across pages, header repeated** | The CI conditions table continues on page 2 with its header row repeated | Merge a table on the next page into the previous one and drop the repeated header; the clause gets pages 1–2 | `test_pdf_split_table_is_merged_with_page_range` (a mutation removing the merge fails it) |
| **"occupation ." / "18 ."** | Words are split at font changes (bold "occupation" + regular ".") and rejoined with a space | Join words that physically touch (gap < 1pt) | `test_touching_words_are_joined` (mutation verified) |
| **"self- injury."** | LibreOffice wraps "self-injury" at its hyphen | A line ending in "-" continues without a space (the hyphen is kept, since there is no automatic hyphenation) | `test_line_ending_in_hyphen_continues_the_word` |
| **PDF table cells kept their line wraps** ("two\nlimbs") | pdfplumber returns a wrapped cell with its newline; the scorer collapsed whitespace, so it hid this | Rejoin cell lines like prose (keeping a hyphen at a wrap); the **scorer compares cells strictly**. Found by the M8b cross-format check. | `test_pdf_cells_rejoin_wrapped_lines`, `test_scorer_does_not_forgive_wrapped_table_cells` |
| **HTML title empty** | The title is a header inside pandoc's `title-block-header` div | Read the header inside that div | per-document metadata check |
| **Clause spans pages** | PW-DIS-OWN 3.2: lead on p.1, table on p.2 | Each clause has `page_start`/`page_end` | page checks in the score |

## 4. Results (`reports/document_parsing.md`)

| Metric | DOCX | HTML | PDF |
|---|---:|---:|---:|
| Documents reproduced exactly | 12 / 12 | 12 / 12 | 12 / 12 |
| Section recall / precision | 100% / 100% | 100% / 100% | 100% / 100% |
| Clause recall / precision | 100% / 100% | 100% / 100% | 100% / 100% |
| Clause text exact | 100% | 100% | 100% |
| Table recall (every cell) | 100% | 100% | 100% |
| Clauses spanning pages | — | — | 5 (every clause with a table) |

PDF went from 4 imperfect documents (6 clauses with text differences) to 0 after the two
text-reconstruction fixes.

**What these numbers do and do not show.** The corpus is clean, born-digital and rendered by
one toolchain, so 100% is the expected ceiling, and the score proves the pipeline is lossless
on it. It does not show robustness to scanned, multi-column or borderless documents. Those
would need new test documents, scored the same way.

## 5. Stale renders are refused

`build/corpus/manifest.json` records each source's SHA-256 at render time. `corpus parse`
refuses to run if a source changed since, because scoring a parse against a different source
would be meaningless.
