"""Grounded answer generation with a local model via Ollama's chat API (Milestone 10b).

Decision (learner): ``qwen3.5:9b`` on this machine; the same local-only rule as embeddings
(``require_local``), so no question or clause text leaves the machine.

The model must answer **only from the numbered clauses it is given** and return JSON that
follows a schema (Ollama structured outputs):

    {"answer": str, "citations": [clause keys], "insufficient_evidence": bool}

A schema makes the answer machine-checkable: citations can be compared with the gold
evidence, and abstention is an explicit field, not a phrase to search for.
Temperature 0 and a fixed seed make runs repeatable.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from insuregraph.rag.embeddings import EmbeddingError, require_local

INSUFFICIENT = "INSUFFICIENT_EVIDENCE"
SEED = 742026
SCHEMA = {
    "type": "object",
    "properties": {
        "answer": {"type": "string"},
        "citations": {"type": "array", "items": {"type": "string"}},
        "insufficient_evidence": {"type": "boolean"},
    },
    "required": ["answer", "citations", "insufficient_evidence"],
}
SYSTEM_PROMPT = (
    "You answer questions about fictional insurance documents for a test system.\n"
    "Rules:\n"
    "1. Use ONLY the clauses provided. Never use outside knowledge.\n"
    "2. Cite every clause you rely on by its key, exactly as shown in square brackets, in "
    "'citations'.\n"
    "3. If the clauses do not contain the answer, set insufficient_evidence to true, set "
    f"answer to {INSUFFICIENT} and citations to [].\n"
    "4. Questions about specific customers, policies, claims or beneficiaries need records "
    "that are not in these clauses: answer them only if the clauses state the fact.\n"
    "5. Be concise and quote numbers and dates exactly as written."
)


# Hybrid GraphRAG (M13c): the same rules, plus numbered graph facts as a second kind of
# evidence. Only the evidence changes between the systems; model, schema and settings do not.
HYBRID_SYSTEM_PROMPT = (
    "You answer questions about fictional insurance records and documents for a test system.\n"
    "You are given graph facts (records from the insurer's knowledge graph, keys like [G1]) "
    "and clauses (from the policy documents).\n"
    "Rules:\n"
    "1. Use ONLY the graph facts and clauses provided. Never use outside knowledge.\n"
    "2. Cite every graph fact and clause you rely on by its key, exactly as shown in square "
    "brackets, in 'citations'. Each citation is the key alone (for example G4 or "
    "PW-DIS-OWN@1#PW-DIS-OWN-2.1), never the text that follows it.\n"
    "3. If the facts and clauses do not contain the answer, set insufficient_evidence to true, "
    f"set answer to {INSUFFICIENT} and citations to [].\n"
    "4. Graph facts answer questions about specific customers, policies, claims and "
    "beneficiaries. A 'governed by' fact says which document version applies to a policy; "
    "the clauses given are from that version.\n"
    "5. Be concise and quote numbers, amounts, IDs and dates exactly as written."
)


# Hybrid v2 (M14a-2): v1 plus two rules aimed at the failure modes M13 found. Everything else
# (model, schema, settings, evidence layout) is v1's, so v2 vs v1 isolates these rules.
V2_RULES = (
    "6. A graph fact stating that there are none (for example 'has no claims') answers the "
    "question: say there are none and cite that fact. It is not missing evidence.\n"
    "7. State what the cited facts or clauses say, not only a title, a label or 'yes': include "
    "the defining words, the numbers and, when asked, the clause that states it."
)
HYBRID_V2_SYSTEM_PROMPT = HYBRID_SYSTEM_PROMPT + "\n" + V2_RULES


def build_hybrid_prompt(question: str, facts: list[tuple[str, str]],
                        clauses: list[tuple[str, str]]) -> str:  # fmt: skip
    # Facts use the clause layout (key on its own line): with "[G4] text" on one line the model
    # copied the whole line into 'citations' (13c smoke run), which scores as invented.
    fact_text = "\n\n".join(f"[{key}]\n{text}" for key, text in facts) or "(none)"
    clause_text = "\n\n".join(f"[{key}]\n{text}" for key, text in clauses) or "(none)"
    return (f"Graph facts:\n\n{fact_text}\n\nClauses:\n\n{clause_text}\n\n"
            f"Question: {question}")  # fmt: skip


class GenerationError(RuntimeError):
    """The generation model is unreachable or returned something unusable."""


@dataclass
class Generated:
    answer: str
    citations: list[str]
    insufficient_evidence: bool
    prompt_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0
    raw: str = ""
    notes: list[str] = field(default_factory=list)


def parse_generation(raw: str) -> tuple[str, list[str], bool]:
    """The model's JSON as (answer, citations, insufficient_evidence).

    Citations are normalised to bare clause keys (the prompt shows them in square brackets).
    The ``INSUFFICIENT_EVIDENCE`` answer counts as abstention even if the flag says otherwise,
    so the two ways a model can abstain are treated the same. Anything off the schema raises.
    """
    try:
        parsed = json.loads(raw)
        answer = str(parsed["answer"])
        if not isinstance(parsed["citations"], list):
            raise TypeError("citations is not a list")
        citations = [str(c).strip("[] ") for c in parsed["citations"]]
        insufficient = bool(parsed["insufficient_evidence"]) or answer.strip() == INSUFFICIENT
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise GenerationError(f"Model output does not follow the schema: {raw[:200]!r}") from exc
    return answer, citations, insufficient


def ollama_chat_json(
    url: str,
    model: str,
    messages: list[dict[str, str]],
    schema: dict[str, Any],
    timeout: float = 300.0,
) -> tuple[str, dict[str, Any]]:
    """One local chat call with structured output: (the model's JSON text, Ollama's response).

    Shared by answer generation (M10) and clause extraction (M11). Temperature 0, a fixed seed
    and thinking off make runs repeatable; ``require_local`` keeps every call on this machine.
    """
    try:
        url = require_local(url)
    except EmbeddingError as exc:  # same local-only rule, generation wording
        raise GenerationError(str(exc)) from exc
    body = {
        "model": model, "stream": False, "think": False, "format": schema,
        "options": {"temperature": 0, "seed": SEED}, "messages": messages,
    }  # fmt: skip
    req = urllib.request.Request(f"{url}/api/chat", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})  # fmt: skip
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (local only)
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:200]
        raise GenerationError(f"Ollama returned HTTP {exc.code} for {model!r}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
        raise GenerationError(f"Cannot reach Ollama at {url} ({exc})") from exc
    return data.get("message", {}).get("content", ""), data


def build_user_prompt(question: str, contexts: list[tuple[str, str]]) -> str:
    clauses = "\n\n".join(f"[{key}]\n{text}" for key, text in contexts)
    return f"Clauses:\n\n{clauses}\n\nQuestion: {question}"


@dataclass
class OllamaChat:
    model: str
    url: str
    timeout: float = 300.0

    def __post_init__(self) -> None:
        try:
            self.url = require_local(self.url)
        except EmbeddingError as exc:  # same local-only rule, generation wording
            raise GenerationError(str(exc)) from exc

    def generate(self, question: str, contexts: list[tuple[str, str]], *,
                 system: str = SYSTEM_PROMPT, user: str | None = None) -> Generated:  # fmt: skip
        """``system``/``user`` replace the M10 prompt (hybrid GraphRAG, M13c)."""
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user or build_user_prompt(question, contexts)},
        ]
        started = time.perf_counter()
        raw, data = ollama_chat_json(self.url, self.model, messages, SCHEMA, self.timeout)
        seconds = time.perf_counter() - started
        answer, citations, insufficient = parse_generation(raw)
        return Generated(
            answer=answer, citations=citations, insufficient_evidence=insufficient,
            prompt_tokens=int(data.get("prompt_eval_count") or 0),
            output_tokens=int(data.get("eval_count") or 0), seconds=seconds, raw=raw,
        )  # fmt: skip
