"""One structured log line per RAG request (Milestone 14c).

Every answer a system produces, or fails to produce, writes one JSON line on the logger
``insuregraph.rag.request``: enough to see **what the pipeline did** (how many entities and graph
facts, which retrieval mode, how many clauses, the top score, the outcome, tokens, time) and to
count failures, and nothing that identifies a person or reveals the question:

- no question text and no answer text (they can contain names, IDs and health details);
- no customer, policy or claim IDs, and no names; the principal is logged as its kind only
  (``staff`` / ``customer``);
- a random request ID, so one line can be matched with the evaluation report or a trace.

The fields are an allow-list built here (``record``), not a dump of objects that would leak new
fields as the code grows. ``tests/test_request_log.py`` checks that a question's IDs and names
never appear in the line.
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any

logger = logging.getLogger("insuregraph.rag.request")


def record(*, system: str, principal_kind: str, rag: Any = None, detail: Any = None,
           seconds: float, k: int, threshold: float, error: BaseException | None = None,
           ) -> dict[str, Any]:  # fmt: skip
    """The allow-listed fields of one request. ``rag`` is a ``RagAnswer``; ``detail`` a
    ``HybridAnswer`` (hybrid systems only)."""
    out: dict[str, Any] = {
        "event": "rag_request",
        "request_id": uuid.uuid4().hex[:12],
        "system": system,
        "principal": principal_kind,
        "k": k,
        "threshold": threshold,
        "total_ms": round(seconds * 1000),
    }
    if detail is not None:
        ctx, ret = detail.context, detail.retrieval
        res = ctx.resolution
        out |= {
            "entities": sum(len(getattr(res, f)) for f in
                            ("policies", "customers", "claims", "products", "documents")),
            "graph_facts": len(ctx.facts),
            "not_found": len(ctx.notes),  # includes "not visible to this principal"
            "scope_versions": len(ctx.scope),
            "retrieval": ret.mode,
            "pins": len(ret.pins),
        }  # fmt: skip
    if rag is not None:
        gen = rag.generated
        out |= {
            "contexts": len(rag.contexts),  # graph facts + clauses given to the model
            "top_score": round(rag.scores[0], 3) if rag.scores else None,
            "outcome": "answered" if not rag.abstained else f"abstained:{rag.abstained_by}",
            "citations": len(rag.citations),
            "prompt_tokens": getattr(gen, "prompt_tokens", None),
            "model_ms": round(gen.seconds * 1000) if gen is not None else None,
            "retrieval_ms": round(rag.retrieval_seconds * 1000),
        }
    if error is not None:
        out |= {"outcome": "error", "error": type(error).__name__}
    return out


def log_request(**fields: Any) -> dict[str, Any]:
    line = record(**fields)
    logger.info(json.dumps(line, sort_keys=True))
    return line
