"""The question-answering systems under comparison, behind one interface (Milestone 14a).

Each system answers an ``EvalCase`` and returns its ``RagAnswer`` (what the M10b scorer reads)
plus, for hybrid systems, the graph context and retrieval behind it (what the report shows).
The comparison loop (``evaluation.comparison``) runs every system on every case through this
interface, so adding a variant (hybrid v2 in 14a-2) adds a column, not a new loop.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import date
from typing import Any, Protocol

from insuregraph.evaluation.goldset import EvalCase
from insuregraph.graph.chunks import search
from insuregraph.rag.access import Principal
from insuregraph.rag.baseline import RagAnswer, answer_question
from insuregraph.rag.entities import Lexicon, load_lexicon, resolve
from insuregraph.rag.graph_context import build_context
from insuregraph.rag.hybrid import hybrid_retrieve
from insuregraph.rag.hybrid_answer import HybridAnswer, answer_hybrid
from insuregraph.rag.request_log import log_request


@dataclass
class SystemAnswer:
    rag: RagAnswer
    detail: HybridAnswer | None = None  # graph context + retrieval (hybrid systems only)


class System(Protocol):
    name: str

    def answer(self, case: EvalCase) -> SystemAnswer: ...


@dataclass
class Settings:
    """What every system shares: the M10 baseline's settings."""

    driver: Any
    database: str
    embedder: Any
    chat: Any
    k: int = 5
    threshold: float = 0.75
    fetch: int = 20
    as_of: date | None = None  # data snapshot date for status facts (M14c)


def _logged(system: Any, case: EvalCase, run: Any) -> SystemAnswer:
    """Run one request and write its log line (M14c), on success and on failure."""
    s, started = system.s, time.perf_counter()
    kind = Principal.parse(case.principal).kind
    common = {"system": system.name, "principal_kind": kind, "k": s.k, "threshold": s.threshold}
    try:
        out = run()
    except Exception as exc:
        log_request(**common, seconds=time.perf_counter() - started, error=exc)
        raise
    log_request(**common, rag=out.rag, detail=out.detail, seconds=time.perf_counter() - started)
    return out


class BaselineSystem:
    """M10: the question's nearest chunks in the whole vector index."""

    name = "baseline"

    def __init__(self, s: Settings) -> None:
        self.s = s

    def answer(self, case: EvalCase) -> SystemAnswer:
        return _logged(self, case, lambda: self._answer(case))

    def _answer(self, case: EvalCase) -> SystemAnswer:
        s = self.s
        started = time.perf_counter()
        hits = search(s.driver, s.database, s.embedder, case.question, s.fetch)
        seconds = time.perf_counter() - started
        rag = answer_question(case.question, hits, s.chat, k=s.k, threshold=s.threshold)
        rag.retrieval_seconds = seconds
        return SystemAnswer(rag)


class HybridSystem:
    """M13: entities → graph facts with paths → scoped retrieval → the same model.

    ``variant="v2"`` (M14a-2) adds two prompt rules and filters version-diff facts; its name is
    ``hybrid-v2``. v1 keeps the name ``hybrid``, so earlier reviews still apply to it."""

    def __init__(self, s: Settings, lexicon: Lexicon | None = None, variant: str = "v1") -> None:
        self.s = s
        self.variant = variant
        self.name = "hybrid" if variant == "v1" else f"hybrid-{variant}"
        self.lexicon = lexicon or load_lexicon(s.driver, s.database)

    def answer(self, case: EvalCase) -> SystemAnswer:
        return _logged(self, case, lambda: self._answer(case))

    def _answer(self, case: EvalCase) -> SystemAnswer:
        s = self.s
        started = time.perf_counter()
        ctx = build_context(s.driver, s.database, resolve(case.question, self.lexicon),
                            principal=Principal.parse(case.principal), as_of=s.as_of)  # fmt: skip
        retrieval = hybrid_retrieve(s.driver, s.database, s.embedder, ctx, s.fetch)
        seconds = time.perf_counter() - started
        detail = answer_hybrid(ctx, retrieval, s.chat, k=s.k, threshold=s.threshold,
                               variant=self.variant)  # fmt: skip
        detail.rag.retrieval_seconds = seconds
        return SystemAnswer(detail.rag, detail)
