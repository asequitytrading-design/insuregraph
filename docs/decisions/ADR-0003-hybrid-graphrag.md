# ADR-0003: Hybrid GraphRAG retrieval and its evaluation

- **Status:** Accepted (2026-12-13, learner)
- **Context milestone:** M13: hybrid GraphRAG
- **Related:** ADR-0002 (versions and effective dates), `docs/GRAPHRAG.md`, `docs/EVALUATION.md`

## Context

The M10 vector baseline refused 6 of 7 answerable document questions, because the documents
alone do not say which version governs a policy. M12 put exact `GOVERNED_BY` edges and
(noisier) clause → concept links into the graph. M13 must use the graph without making the
comparison with M10 unfair, and without trusting the noisy links as facts.

## Decision

1. **Expectations (1a).** Structured golden questions about one customer or policy (GQ-001…007)
   are answerable from the graph neighbourhood, scored by facts from the oracle rows.
   Portfolio-wide ones (GQ-008…014) still expect abstention. Text2Cypher is out of scope. Both
   systems are scored under the same expectations; the M10 commands keep theirs.
2. **Concept links (2a).** Only `DEFINES` and `EXCLUDES`, and only when the question names the
   relation ("definition", "exclusion", "not covered"), narrowed to the concepts it names.
   `MENTIONS` is never used.
3. **No anchor (3a).** A question with no resolved entity falls back to the M10 vector search,
   and this is recorded as such.
4. **Resolution by rules, not a model.** IDs, product names or unique types, and document kind
   plus product. Ambiguity is reported, never guessed.
5. **Filter, then rank.** With a scope, every chunk in scope is scored by exact cosine in the
   same Cypher query as the traversal.
6. **Only the evidence changes.** The model, temperature, seed, schema, k and model abstention
   are the baseline's. The score threshold applies only when there are no graph facts.

## Consequences

- Graph facts are citable evidence with visible paths; every answer's evidence can be audited.
- Results are measured, not tuned (failure modes in `docs/GRAPHRAG.md` §6 go to M14).
- Prompt cost rises (+55% tokens on the golden set).
- Questions with no entity get no benefit from the graph.
