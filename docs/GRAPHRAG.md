# Hybrid GraphRAG (Milestone 13)

The M10 baseline answers from documents alone: it embeds the question, takes the nearest
chunks, and asks a local model to answer only from them. It refused 6 of 7 answerable document
questions. They all asked about a **specific policy or version**, and nothing in the documents
says which wording governs which policy. M13 asks the knowledge graph first.

Decisions are in [ADR-0003](decisions/ADR-0003-hybrid-graphrag.md). The reports are
`reports/retrieval_eval_hybrid.md` and `reports/answer_eval_hybrid.md`.

## 1. The pipeline

```mermaid
flowchart LR
  Q[Question] --> ER[1. Entity resolution<br/>rules, no LLM]
  ER --> GC[2. Graph context<br/>facts G1..Gn with paths<br/>+ versions in scope]
  GC --> HR[3. Hybrid retrieval<br/>scope → exact cosine<br/>relation pins]
  ER -. nothing resolved .-> VB[Vector index search<br/>= the M10 baseline]
  VB --> GEN
  HR --> GEN[4. Generation<br/>same model, schema, k<br/>facts + clauses, cited]
  GEN --> A[Answer + citations<br/>paths and chunks in the report]
```

Everything runs on this machine. The graph, the chunks **and** their embeddings live in one
Neo4j database: `Chunk.emb_bge_m3` is a node property, searched with Neo4j's own vector index,
and `(:Chunk)-[:FROM_CLAUSE]->(:Clause)` connects them to the graph. So graph traversal and
vector scoring happen **in one Cypher query**, with no second store to keep in sync. A
separate vector database (Qdrant, pgvector, …) would return chunk IDs that then need a lookup
in the graph.

| Step | Module | Command to inspect it |
|---|---|---|
| 1. Entity resolution | `rag/entities.py` | `insuregraph rag context "…"` |
| 2. Graph context | `rag/graph_context.py` | `insuregraph rag context "…"` |
| 3. Hybrid retrieval | `rag/hybrid.py` | `insuregraph rag context --retrieve "…"`, `eval retrieval --system hybrid` |
| 4. Generation | `rag/hybrid_answer.py`, `rag/generate.py` | `eval answers --system hybrid [--only GQ-016#1]` |

## 2. Entity resolution (13a)

Deterministic rules read the question for things the graph knows by name. The lexicon of
product names, types and document kinds is read **from the graph**.

| Entity | Rule | Example |
|---|---|---|
| Policy, customer, claim, product | ID pattern | `POL00333`, `CUST0001`, `CLM00012`, `PR_DIS_OWN` |
| Product | Name, else a product type that **only one** product has | "Whole Life" → `PR_WHOLE`; "critical illness" → `PR_CI_PLUS`; "disability" fits two products → *reported as ambiguous, not guessed* |
| Document | Kind word ("wording", "brochure", "claim guidelines") **and** a resolved product | "the critical-illness wording" → `PW-CI-PLUS` |
| Version | "versions 1 and 2", "v2" | (1, 2) |

"Definition" is deliberately not a kind word. "Which disability *definition* applies"
asks about a concept, not about the shared definitions document. Whether an ID exists is
checked against the graph in step 2. An unknown ID becomes a note and contributes no facts.

## 3. Graph context: facts with paths (13a)

Read-only Cypher collects the neighbourhood of each resolved entity. Every row becomes a
**fact**: a numbered sentence the model can cite (`G5`) and the path it came from.

```text
G5  Policy POL00333 is governed by PW-DIS-OWN@1 (…, version in force from 2017-01-01 to
    2021-12-31; the issue date 2017-02-17 falls within it)
    path: (:Policy {policy_id: 'POL00333'})-[:GOVERNED_BY]->(:DocumentVersion {key: 'PW-DIS-OWN@1'})
```

| Entity | Facts |
|---|---|
| Policy | status, dates, amounts (exact: minor units → `INR 3,400,000.00`); product; policyholder; insured; **governing version** (M12 `GOVERNED_BY`); claims; beneficiaries and their allocation total |
| Customer | name; each policy held or insured, by role |
| Claim | → its policy (then the policy's facts) |
| Document + two versions | each version's dates; the **diff** from M8b `SUPERSEDES {text_changed}`: changed, added and removed clauses |
| Product (only if nothing more specific) | the document versions that apply, with dates |

**The scope** is the set of document versions retrieval may use. The first rule that applies
wins: a resolved policy → its governing wording; a resolved document → the versions named (or
all); a resolved product → its documents. Otherwise there is no scope.

**Data minimisation:** customers appear with ID and name only. A test checks that the queries
never read date of birth, income, occupation, contact details or city. Authorisation before
retrieval is M14 work.

## 4. Hybrid retrieval (13b)

1. **Filter, then rank.** Every chunk of the versions in scope is scored with
   `vector.similarity.cosine`. It is exact, not approximate, and cheap for a few dozen chunks.
   Its score is the index's score: the same chunk gives 0.9054… both ways. The brochure that
   says "60 days" cannot reach a policy issued in 2017, because it is not in scope.
2. **Pins only when the question names a relation** (decision 2a):
   - "definition" → `DEFINES`, "exclusion" / "not covered" → `EXCLUDES`, narrowed to the
     concepts the question names and their subclasses;
   - for a version diff, the changed clauses of both versions, kept only if they are
     exclusions when the question asks about exclusions.

   `MENTIONS` is never used (about 45% precise, M11).
3. **No scope → the M10 search, unchanged** (decision 3a).

Why there are no blind pins: GQ-017 asks for the waiting period. Its gold clause is **4.1**
("90 days"), but `DEFINES WaitingPeriod` points at **2.3**. Pinning by concept alone would
have put the wrong clause first. With no relation word in the question, similarity inside the
scope found 4.1 at rank 1.

### Retrieval results (strict, 7 cases with gold evidence, no LLM)

| Metric | Baseline | Hybrid |
|---|---:|---:|
| precision@1 | 0.000 | **0.857** |
| recall@5 | 0.381 | **0.952** |
| recall@10 | 0.771 | **1.000** |
| MRR | 0.214 | **0.905** |

All 6 cases the graph anchors put a gold clause at rank 1. For example, GQ-016 #2 went from
rank 13 to 1, because the baseline had found clause 2.1 in the *wrong version*. GQ-018's top 5
are exactly its 5 gold clauses. The remaining gap is GQ-015 (no entity, falls back: rank 3).

## 5. Generation and the answer evaluation (13c)

Everything except the evidence is the M10 baseline's: `qwen3.5:9b`, temperature 0, fixed seed,
the JSON schema, k = 5, and model abstention. Two differences:

- the prompt has a **"Graph facts"** section, laid out like the clauses (key on its own line);
- the **score threshold applies only without graph facts**. Facts are exact records, so a low
  clause similarity says nothing about them.

**Expectations (decision 1a).** GQ-001 to GQ-007 are about one customer or policy, so they are
answerable from the graph and scored by facts from the oracle rows. GQ-008 to GQ-014 are
portfolio-wide, so they still expect abstention: answering them needs generated Cypher
(Text2Cypher), not a neighbourhood. Both systems are scored under these expectations, in one
run. The M10 commands keep their own expectations, so the committed M10 reports stay valid.

### Answer results (22 cases, one run, 2026-12-13)

| Metric | Baseline | Hybrid |
|---|---:|---:|
| Abstention accuracy | 0.409 | **0.955** |
| Answered / correct abstain / false abstain / unsupported | 1 / 8 / 13 / 0 | **13 / 8 / 1 / 0** |
| Fact recall (answered, answerable) | 0.000 | 0.603 |
| Citation recall, strict | 0.667 | **0.952** |
| Faithfulness proxy | — | 1.000 |
| Invented citations | 0 | 0 |
| Prompt tokens (all cases) | 12,215 | 18,917 (**+55%**) |

- **Answered from the graph:** GQ-001…004, 006, 007 (fact citations with paths), GQ-016 ×2,
  GQ-017 ×3, GQ-018 (graph facts plus clauses in the right version).
- **Still refused correctly:** GQ-008…014 (no entity) and GQ-019 (dental). GQ-019 *did* get
  Whole Life facts and clauses, and the model still found no answer in them.
- **GQ-015 is unchanged:** no anchor, so it is the baseline. That's honest: the graph adds
  nothing to a general question.

## 6. Failure modes found (the material for M14)

| # | What happened | Lesson |
|---|---|---|
| 1 | The scorer crashed on `G5`: it assumed every citation is a clause key | Clause citation metrics now count clause keys only; graph facts are covered by the invented-citation and faithfulness checks. There is a regression test. |
| 2 | With the richer prompt, the model copied whole lines ("[G4] The insured…") into `citations`: 9 "invented" in 3 answers. The M10 prompt never triggered this. | Fixed in the prompt (same layout for facts and clauses, "the key alone"), **not** by loosening the parser. A schema `enum` of the given keys would guarantee it, but it changes decoding, not just evidence. That's an M14 hardening option. |
| 3 | **GQ-005: a negative fact read as missing evidence.** It saw `G6: Policy POL00001 has no claims` and answered "insufficient evidence" to "status and amount of *each claim*". GQ-004, worded differently, got it right. | "There are none" is an answer. Candidate fix: a prompt rule for empty results. |
| 4 | Terse answers: "Yes" (GQ-007, cites "total 100.00%"), "None" (GQ-004), "PR_TERM20" (GQ-003, no name) | Correct but phrase-matched facts missing. Fact recall (0.603) understates correctness. Candidates: ask for the supporting detail; an LLM judge. |
| 5 | GQ-016: right version and clause cited, but the answer is only the clause title "Disabled (own occupation)" | Perfect retrieval does not guarantee a complete answer. Both gold facts are verbatim in the cited clause, which the model was given ("…not working in any occupation. This is a modified own-occupation definition…"). The model answered with the title only, so fact recall 0 is right. *Corrected in M14: M13 first called this fact interpretive and absent from every clause; that was wrong (judged from a 400-character excerpt).* |
| 6 | GQ-018 also cites the non-exclusion diff facts (1.1, 3.2) | Over-citation from the graph context. The clause pins were filtered by `EXCLUDES`; the facts were not. |

Nothing was tuned against these results (learner decision): they are the baseline for M14's
per-category comparison and regression analysis.

## 7. Limits

- **Neighbourhood GraphRAG needs an anchor.** Portfolio questions (GQ-008…014) and general ones
  (GQ-015) get nothing from the graph. Text2Cypher or community summaries would be different
  techniques.
- **Rules resolve only what they know:** IDs, product names and types, document kinds. A
  misspelt name or an unseen phrasing resolves to nothing and falls back. That's safe, but it
  is not smarter.
- **Concept pins inherit M11's link quality.** They are used only behind a relation word, and
  `MENTIONS` never.
- **22 cases is a small set.** The differences are large, but single cases move the means a lot.

## 8. After M14: what changed in the pipeline

The M13 pipeline is unchanged in shape; M14 added, in order of the request:

1. **Principal** (`--as staff | customer:CUST0001`). Every graph-context query carries the access
   predicate. Another customer's policy looks exactly like a missing one, and its facts never
   reach the model ([`SECURITY_REVIEW.md`](SECURITY_REVIEW.md) T2–T4).
2. **Dated status facts:** "status ACTIVE as of 2026-12-31 (the data snapshot date)".
3. **hybrid-v2** (optional system): prompt rules for negative facts and supporting detail;
   diff facts kept only for pinned clauses.
4. **One log line per request** (counts and timings only), and **exit code 3** with one line
   when Neo4j or Ollama is down.

`insuregraph rag ask "…" --as customer:CUST0001` runs it end to end. The M13 failure modes 3, 5
and 6 (§6) were addressed by v2: GQ-005 is answered, GQ-018 cites only exclusions, and GQ-016
states the definition *in some runs*. That last one is why the comparison now runs twice
([`EVALUATION.md`](EVALUATION.md) §6–7).
