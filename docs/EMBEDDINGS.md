# Chunks, Embeddings and the Vector Index

Milestone 9. Clause chunks are embedded locally and stored, with their vectors, in the same Neo4j
database as the structured and document graphs.

Decisions (2026-12-12, learner):
- **one chunk per clause**, with a context header;
- **bge-m3** through **local Ollama**;
- vectors in a **Neo4j vector index**.

**Data transfer: none.** Embeddings are computed on this machine (`OLLAMA_URL` must be localhost;
the client refuses anything else).

```mermaid
flowchart LR
  P["canonical PDF parse (M8)"] --> CH["build_chunks<br/>1 chunk per clause<br/>+ context header"]
  CH --> N["(:Chunk)-[:FROM_CLAUSE]->(:Clause)"]
  CH --> E["OllamaEmbedder<br/>bge-m3 @ localhost<br/>(only changed text)"]
  E --> N
  N --> IX["VECTOR INDEX insuregraph_chunk_bge_m3<br/>1024 dims, cosine"]
  Q["query"] --> E2["embed query"] --> S["SEARCH … VECTOR INDEX … LIMIT k"]
  IX --> S
```

Commands:
- `insuregraph corpus chunks [--report reports/chunk_statistics.md]` (offline);
- `insuregraph neo4j embed [--dry-run] [--model …]`;
- `insuregraph neo4j verify-embeddings`;
- `insuregraph neo4j search "…" [-k 5]`.

Settings: `EMBEDDING_MODEL` (default `bge-m3`) and `OLLAMA_URL` (default
`http://localhost:11434`). `insuregraph config show` shows them.

## 1. Chunking

```text
Disability Own Occupation: Policy Wording — PW-DIS-OWN version 2 (in force from 2022-01-01)
Section 4: When benefit starts
4.1 Waiting period length. The waiting period is 60 days of continuous disability. …
```

- **The header carries what a bare clause lacks:** the product, the version and when it applies.
  Five wordings have a "waiting period" clause; the header makes their embeddings differ.
- **Tables are written as `cell | cell` rows**, so values such as "INR 2,50,000" are retrievable.
- **Size limit 2000 characters** (about 500 tokens). A longer clause is split at sentence ends,
  each part repeating the header, and tables are never split. No clause needs splitting today.
- **IDs are deterministic:** `<doc>@<version>#<clause_id>#<part>`. Each chunk keeps its page
  range and clause through `FROM_CLAUSE`, so every chunk traces to its source location.

Statistics (`reports/chunk_statistics.md`):
- 139 chunks for 139 clauses, 0 split;
- 181 / 277 / 690 characters (min / median / max);
- 5 chunks contain table rows and 5 span pages.

## 2. Embeddings and the index

| Rule | Why |
|---|---|
| One property and one index **per model** (`emb_bge_m3`, `insuregraph_chunk_bge_m3`) | M10 can compare models on the same chunks without reloading |
| `emb_<model>_sha` records the embedded text's SHA-256 | Re-runs embed only changed chunks; run 2 embedded 0 of 139 |
| Index dimensions come from the model's actual output (1024) | No hard-coded size that breaks when the model changes |
| Query with the **`SEARCH` clause** | `db.index.vector.queryNodes` is deprecated on Neo4j 2026.x (the server warned) |
| Read the sha with `c[$prop]` (dynamic property) | Avoids a "property does not exist" warning on the first run |
| Local-only `OLLAMA_URL` | Document text must not leave the machine; a remote service needs approval and a code change |

### Live results (2026-12-12)

| Run | Chunks created | Embedded | Skipped | Time | Verification |
|---|---:|---:|---:|---:|---|
| 1 | 139 | 139 | 0 | 2.8 s | — |
| 2 | 0 | 0 | 139 | 0 s | PASS: counts, no stale vectors, index ONLINE 100%, 5/5 self-matches at score 1.0 |

## 3. A first look at retrieval, and why vectors are not enough

`insuregraph neo4j search "waiting period for disability own occupation" -k 4`:

```
0.8643  PW-DIS-OWN v2 PW-DIS-OWN-4.1  p.2  4.1 Waiting period length. … 60 days …
0.8624  PW-DIS-OWN v1 PW-DIS-OWN-4.1  p.2  4.1 Waiting period length. … 90 days …
0.8611  PW-DIS-OWN v1 PW-DIS-OWN-2.3  p.1  2.3 Waiting period. …
0.8602  PW-DIS-OWN v2 PW-DIS-OWN-2.3  p.1  2.3 Waiting period. …
```

The right clause is found, but **v1 and v2 score almost the same** (0.8643 vs 0.8624). They
give different answers (60 vs 90 days), and which one is right depends on the policy's issue
date. Vector similarity cannot know that. A graph traversal can: the M8b query resolves
POL00255 to `PW-DIS-OWN@1`. This is the case for M10's baseline (to measure the problem) and
M13's hybrid retrieval (to fix it).

**Second finding (learner's search): a vocabulary mismatch.** For the query "which exclusions apply
to critical illness", the top hit is the *covered conditions* table (3.2), and only one of the
five critical-illness exclusions (5.2) is in the top 5; a brochure ranks fifth. The corpus never
uses the word "exclusions". Section 5 is titled "What we do not cover", and its clauses say "We
do not pay for…". The query's "exclusions … conditions" overlaps more with "Covered
**conditions**". Possible remedies to compare in M10–M13:
- keyword (BM25) retrieval alongside vectors;
- query expansion;
- the concept links extracted in M12 (`EXCLUDES`), which name exclusions explicitly whatever
  the wording.
