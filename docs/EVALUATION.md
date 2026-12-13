# Evaluation: Baseline Vector RAG

Milestone 10. One golden set, one harness, every system scored the same way, starting with the
pure vector baseline.

Decisions (2026-12-12, learner):
- generation model **qwen3.5:9b** (local, via Ollama);
- abstention by **prompt and score threshold**;
- a **pure vector baseline**, with no date filtering, so M13 can show what the graph adds.

## 1. The golden set (`insuregraph.evaluation.goldset`)

| Cases | Source | Expected from a documents-only system |
|---|---|---|
| 14 structured (GQ-001…014) | M6 query pack + oracle answers | **abstain**: the facts are in the graph, not in documents |
| 7 document cases with evidence (GQ-015…018) | `corpus/gold/document_questions.json` | answer, citing the gold clauses (version-specific) |
| 1 abstention case (GQ-019) | same | **abstain**: no evidence anywhere in the corpus |

"policy X / Y" in a question is replaced by the case's real policy (e.g. POL00333).

## 2. M10a: retrieval only, no language model

`insuregraph eval retrieval --report reports/retrieval_eval.md` retrieves the top 20 chunks per
question (deduplicated by clause) and scores them against the gold evidence:
- precision@k, recall@k and MRR, for k = 1, 3, 5, 10;
- **strict** (the gold clause *in the gold version*) and **version-blind** (any version).

| Metric | Strict | Version-blind |
|---|---:|---:|
| recall@1 | 0.000 | 0.000 |
| recall@5 | 0.381 | 0.571 |
| recall@10 | 0.771 | 0.905 |
| MRR | 0.214 | 0.284 |

### What the numbers say

1. **The gold clause is never ranked first.** Questions phrased around "the wording in force
   at its issue date" match clause 1.1 ("This version applies to policies issued…") better
   than the definition itself (GQ-016: gold at rank 10 and 13).
2. **The version problem, measured.** Recall@5 is 0.38 strict against 0.57 version-blind. For
   GQ-016#2 (a 2022 policy), the *v1* definition outranks the correct v2 (blind rank 10,
   strict 13).
3. **A score threshold cannot separate answerable from unanswerable.**

   | Top-1 similarity | min | mean | max |
   |---|---:|---:|---:|
   | Answerable (7) | 0.767 | 0.806 | 0.847 |
   | Should abstain (15) | 0.711 | 0.767 | 0.836 |

   The ranges overlap. GQ-010 (structured, 0.836) and GQ-019 (dental, 0.800) score above the
   weakest answerable case. **Consequence for M10b:** a threshold can only safely reject
   clearly off-topic queries (below about 0.76). Most abstentions must come from the model's
   explicit `INSUFFICIENT_EVIDENCE` answer. That is why both safeguards were chosen.

## 3. M10b: answer generation and answer metrics

`insuregraph eval answers --report reports/answer_eval.md` runs the baseline pipeline on all 22
cases and scores what the model says (`insuregraph.evaluation.answers`):

```mermaid
flowchart LR
  Q[Golden case] --> R[Vector search, top 20] --> B["Top 5 clauses + threshold 0.75"]
  B -->|below threshold| A1[abstain, no model call]
  B -->|above| G["qwen3.5:9b, JSON schema, temperature 0"] --> S[Answer metrics]
  A1 --> S
```

- **Generation** (`rag/generate.py`): local Ollama, temperature 0, fixed seed, and a JSON schema
  `{answer, citations, insufficient_evidence}`, so abstention is a field, not a phrase to search
  for. The prompt allows only the given clauses, requires citations by clause key, and says
  that questions about specific policies or customers need records the clauses don't hold.
- **Metrics**, all computed without another model:
  - **outcome:** `answered`, `correct_abstain`, `false_abstain` (answerable, but abstained) or
    `unsupported_answer` (no evidence, but answered);
  - **fact recall:** gold facts are verbatim clause phrases, so a normalised phrase match;
  - **citations:** precision and recall, strict and version-blind, as in M10a, plus citations
    the model was never shown;
  - **faithfulness (a lexical proxy):** stated gold facts that also appear in a cited clause;
  - **cost:** model calls, tokens and seconds (local, so no money).

### Results (baseline, recorded as is; learner decision 2026-12-12)

| Metric | Value |
|---|---:|
| Abstention accuracy | 0.727 |
| Answered / correct abstain / false abstain / unsupported answer | 1 / 15 / 6 / 0 |
| Abstained by threshold / by model | 5 / 16 |
| Fact recall (the one answered case) | 0.000 |
| Invented citations | 0 |
| Model calls; tokens in / out | 17; 12,215 / 641 |
| Seconds per case, mean / max | 1.3 / 4.2 |

| Case kind | answered | correct abstain | false abstain | unsupported answer |
|---|---:|---:|---:|---:|
| structured (14) | 0 | 14 | 0 | 0 |
| document (8) | 1 | 1 | 6 | 0 |

### What the numbers say

1. **Safe but unhelpful.** No invented facts or citations: all 14 structured questions and the
   dental question (GQ-019) were refused. But 6 of the 7 answerable document cases were refused
   too, so 0.727 accuracy hides that every error is a refusal.
2. **Four refusals are retrieval failures.** The gold clause ranked below the 5 clauses the
   model sees: GQ-016#1 (rank 10), GQ-016#2 (13), GQ-017#3 (7), GQ-018 (7 and later; it needs 5
   clauses). Given what it was shown, abstaining was right.
3. **Two refusals are the policy-to-document gap.** For GQ-017#1 and #2 the right clause was in
   view (ranks 2 and 5), next to other products' waiting-period clauses (90 against 180 days).
   Nothing in the documents says which product or version POL00255 is: that lives in the graph.
   The model correctly refused to guess. Resolving the policy first is what M13 adds.
4. **The one answer named clauses instead of stating them.** GQ-015 answered "…through Section 2,
   Definitions, specifically clauses PW-DIS-OWN-2.1 and PW-DIS-OWN-2.2", so it contains none of
   the gold facts (fact recall 0). A prompt-style issue, left as is to keep the baseline pure.
5. **Strict citation recall above version-blind (0.667 against 0.500) is not a bug.** GQ-015's
   gold is `DD-2.1` plus `PW-DIS-OWN-2.1` in both versions: citing both versions covers 2 of 3
   strict keys but 1 of 2 distinct clauses.

**The bar for M13:** answer the 6 refused cases (graph-resolved policy and version, and better
retrieval) while keeping 0 unsupported answers and 0 invented citations.

## 4. Extraction (Milestone 11)

Concept and product extraction is scored on the M7 gold annotations, not on the golden
questions. Its harness, results and open questions are in [`EXTRACTION.md`](EXTRACTION.md).

## 5. Hybrid GraphRAG against the baseline (Milestone 13)

`insuregraph eval retrieval --system hybrid` and `insuregraph eval answers --system hybrid`
run both systems on the same cases in one run, with the same functions. The golden set gains
a second set of expectations, `expectations="graph"` (decision 1a): GQ-001…007 become
answerable and are scored by facts taken from the oracle rows; everything else is unchanged.
Clause citation metrics count only clause keys (graph facts `G1…` are checked by the
invented-citation and faithfulness metrics). Results and failure modes:
[`GRAPHRAG.md`](GRAPHRAG.md) §4–6.

| (strict) | Baseline | Hybrid |
|---|---:|---:|
| Retrieval recall@5 / MRR | 0.381 / 0.214 | 0.952 / 0.905 |
| Abstention accuracy | 0.409 | 0.955 |
| Unsupported answers / invented citations | 0 / 0 | 0 / 0 |

The M13 bar is met: the 6 refused document cases are answered, plus 6 of 7 entity-anchored
structured cases, with 0 unsupported answers and 0 invented citations.

## 6. The M14 comparison: per category, regressions, repeatability

`insuregraph eval compare --repeat 2 --report reports/comparison.md` runs every system on every
case **twice**, through one interface (`rag/systems.py`), and writes:

- **Inputs**: git commit and dirty flag, golden-set hash, Ollama model digests, graph counts,
  settings (k, threshold, fetch, `as_of`, temperature, seed), dataset version. Two reports can be
  compared only when these match.
- **Repeatability**: a case is *stable* when outcome, answer text and citations are identical in
  every run.
- **Per category** (HANDOVER_SPEC §9 groups, plus "access control" for GQ-020).
- **Changes** case by case, for three pairs: baseline → hybrid, baseline → hybrid-v2, and
  **hybrid → hybrid-v2**, which attributes a change to v2's fixes alone. A regression is a right
  outcome turning wrong, a lower fact or citation recall, more invented citations, or more
  leaked customer data.
- **Learner review**: verdicts in `corpus/gold/answer_review.csv`, tied to the answer by a hash,
  so a reworded answer shows as *stale* rather than inheriting a verdict.

### The systems

| System | What it is |
|---|---|
| baseline | M10: nearest chunks in the whole vector index |
| hybrid | M13 unchanged: entities → graph facts with paths → scoped retrieval |
| hybrid-v2 | hybrid + two prompt rules (a "there are none" fact answers the question; state what the cited evidence says, not only a title, a label or "yes") + diff facts kept only for pinned clauses |

### Results (24 cases, 2 runs, 2026-12-13, after 14c)

| Metric (run 1) | baseline | hybrid | hybrid-v2 |
|---|---:|---:|---:|
| Right outcome | 10 / 24 | 23 / 24 | **24 / 24** |
| False abstain / unsupported answer | 14 / 0 | 1 / 0 | 0 / 0 |
| Fact recall (phrase match) | 0.000 | 0.631 | 0.867 |
| Citation recall, strict | 0.667 | 0.952 | 0.952 |
| Invented citations / leaking cases | 0 / 0 | 0 / 0 | 0 / 0 |
| Stable over 2 runs | 24 / 24 | 23 / 24 | 24 / 24 |
| Prompt tokens | 13,787 | 21,228 | 22,719 |
| **Learner review** (correct / partly / wrong) | — | 8 / 4 / 2 | **13 / 2 / 0** |

Changes: hybrid vs baseline 14 improvements, **0 regressions**; hybrid-v2 vs baseline 15 / 0;
hybrid-v2 vs hybrid 5 / 0. Right outcomes per category (baseline / hybrid / hybrid-v2): one
entity 0/6/7 of 7, portfolio 7/7/7, document 1/1/1, graph + document 0/5/5, versions 0/1/1,
negative 1/1/1, access control 1/2/2.

21 of the 30 verdicts are provisional (proposed by Claude against the sources, marked
`PROVISIONAL`, to be confirmed by the learner). The learner's standard: an item the question asks
for that appears only in the citations, not in the answer, is `partly`.

### Regressions and near-regressions found on the way

There were no regressions in the final run, but the runs before it found three:

| Run | What looked like a regression | What it was |
|---|---|---|
| 14b | `GQ-020#2 access_leaks 0 → 1` ("Neha Reddy") | **A false alarm in the checker.** A visible beneficiary shares a name with an invisible customer. Names now count only when no visible customer has them. |
| 14a-2 | hybrid-v2 GQ-016#1: full definition in run 1, title only in run 2 | **A prompt rule on a 9b model is probabilistic.** Two runs told two stories. |
| 14a-1, 14a-2 | baseline GQ-015 and hybrid GQ-006 changed wording between runs at temperature 0 with a fixed seed | **Ollama on an Apple GPU is not bit-deterministic.** Determinism also varied between sessions. |

### Failure cases that remain

| Case | System | Failure |
|---|---|---|
| GQ-016#1 | hybrid (v1) | Unstable: the clause title in one run, the definition in the other |
| GQ-016#2, GQ-016#1 | hybrid (v1) | Answers with the clause title only (`wrong`) |
| GQ-003 | both hybrids | Product ID without its name (`partly`) |
| GQ-017#3 | both hybrids | Number right, clause only in the citations (`partly`) |
| GQ-007 | both hybrids | "Yes": judged `correct`, but rule 7, which names exactly this case, had no effect |
| GQ-005 | hybrid (v1) | Refuses "each claim" when the fact says there are none (fixed in v2) |
| GQ-008…014 | all | Portfolio questions abstain: neighbourhood GraphRAG needs an anchor |
| GQ-015 | baseline | Says where the definitions are, not what they say |

## 7. Limitations (what these numbers do not show)

- **24 cases.** One case moves a mean by about 4 points. The direction of the differences is
  reliable; their size is not.
- **Two runs.** Enough to *detect* instability, not to estimate how often it happens.
- **Fact recall is phrase matching.** It scored hybrid GQ-015 at 0.33 while the learner's review
  (provisional) says `correct`; paraphrases are missed. Human review is the reference; the metric
  is the cheap, repeatable signal.
- **One verdict per case and system.** A reworded answer needs a new verdict; an unstable case
  shows as stale in some runs.
- **Prompt rules are not guarantees.** Rule 7 fixed GQ-017#1 and not the near-identical
  GQ-017#3. v2's gains are measured on the cases that inspired it (no held-out set), so they
  are optimistic.
- **The golden set was written by the same project** that built the systems (synthetic data,
  authored corpus). Real questions would be messier.
- **One model** (qwen3.5:9b, local). The ranking of systems may not hold for other models.
- **No production-readiness claim.** See [`SECURITY_REVIEW.md`](SECURITY_REVIEW.md) for the open
  controls (authenticated principal, read-only database user, runtime citation check).
