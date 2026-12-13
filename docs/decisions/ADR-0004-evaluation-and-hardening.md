# ADR-0004: Evaluation and hardening of the question path (Milestone 14)

- **Status:** accepted (learner, 2026-12-13)
- **Context:** M13 showed hybrid GraphRAG beating the vector baseline in one run, with failure
  modes recorded and untuned (ADR-0003). HANDOVER_SPEC M14 asks for a repeatable per-category
  comparison with regressions, and hardening: authorisation before retrieval, temporal status,
  error handling, logging, configuration, and a security review. It must make no
  production-readiness claim.

## Decisions

### 1. Principals and authorisation (learner 1a)
- Two principals: **customer** (their own record; policies they hold or are insured on, and
  those policies' claims and beneficiaries) and **staff** (everything). Documents are public.
- **Enforced in the Cypher that reads the facts** (`rag.access.ACCESS_PREDICATE`), not by
  filtering results, so data the asker may not see is never read.
- **Not authorised = not found**, so the system does not confirm that a record exists.
- `build_context` has **no default principal**, so a caller cannot skip it by omission.
- GQ-020 (two cases) and an **independent leak checker** computed from the CSVs, not from the
  predicate it checks.
- *Rejected:* filtering facts after the query (one missed line leaks); a model-side instruction
  ("do not reveal other customers"), which is not a control.

### 2. Hybrid v2 as a separate system (learner 2a)
- v1 stays unchanged and keeps the name `hybrid`, so earlier verdicts still apply. v2 adds two
  prompt rules (negative facts; state the supporting detail) and a diff-fact filter, and is
  compared with v1 directly (`hybrid-v2` vs `hybrid`).
- *Rejected:* a schema `enum` of citation keys. It changes decoding, not evidence, and would
  hide the citation drift the evaluation is meant to see.

### 3. Human review as the reference (learner 3a)
- Verdicts are tied to the answer text by hash. Claude's proposals are marked `PROVISIONAL`
  until the learner confirms them. *Rejected:* an LLM judge (its own bias, on 24 cases).

### 4. No M11 extraction re-run (learner 4a)
- Recorded as future work; the concept links stay as accepted in M12.

### 5. Hardening choices (14c, Claude's proposals within the milestone)
- **Status is dated:** status facts say "as of <snapshot date>" from `DATASET_PROFILE.json`,
  so "now" (snapshot) and "at issue" (issue date, `GOVERNED_BY`) cannot be confused.
- **Service errors:** Neo4j or Ollama unavailable → one line, exit code 3 (new), and the
  traceback only at DEBUG. `open_driver` checks the connection once, so it fails fast instead of
  retrying for ~30 s. Other exceptions still raise: bugs are not hidden.
- **One log line per request:** an allow-list of counts, timings and outcome, and a request ID.
  No question or answer text, IDs or names; the principal is logged by kind only.
- **Settings:** `RAG_K`, `RAG_THRESHOLD`, `RAG_FETCH`, validated, with flags as per-run overrides.

## Consequences

- Final comparison (2 runs): hybrid-v2 24/24 right outcomes, 0 regressions, 0 leaks, 24/24
  stable; learner review (partly provisional) 13 correct / 2 partly / 0 wrong
  (`docs/EVALUATION.md` §6).
- Open controls are listed in `docs/SECURITY_REVIEW.md` §4: authenticated principal, read-only
  database user, runtime citation check, and a query registry test.
- Tests: 580 → 623.
