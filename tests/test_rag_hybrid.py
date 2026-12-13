"""Tests for hybrid retrieval: scope, pins, ordering, fallback (Milestone 13b)."""

from __future__ import annotations

from typing import Any

import pytest

from insuregraph.evaluation.goldset import EvalCase
from insuregraph.evaluation.hybrid_retrieval import CaseComparison, render_comparison
from insuregraph.evaluation.retrieval import score_case
from insuregraph.rag import hybrid as hy
from insuregraph.rag.entities import Resolution
from insuregraph.rag.graph_context import GraphContext
from insuregraph.rag.hybrid import (
    choose_pins,
    hybrid_retrieve,
    named_concepts,
    order_hits,
    relation_cues,
    scoped_search_cypher,
)


def hit(key: str, score: float) -> dict[str, Any]:
    version_key, clause_id = key.split("#")
    doc_id, version = version_key.split("@")
    return {"doc_id": doc_id, "version": int(version), "clause_id": clause_id,
            "score": score, "text": key}  # fmt: skip


@pytest.mark.parametrize(
    ("question", "cues"),
    [("Which disability definition applies to policy POL00333?", ("DEFINES",)),
     ("Which exclusions in the wording changed?", ("EXCLUDES",)),
     ("What is not covered under POL00001?", ("EXCLUDES",)),
     ("What waiting period applies to policy POL00255?", ())],
)  # fmt: skip
def test_relation_cues_come_from_the_question_wording(question: str, cues: tuple) -> None:
    assert relation_cues(question) == cues


def test_named_concepts_skip_generic_ones() -> None:
    names = ["DisabilityDefinition", "Policy", "WaitingPeriod", "OwnOccupation"]
    assert named_concepts("Which disability definition applies to policy X?", names) == (
        "DisabilityDefinition",
    )


DIFF = [
    {"clause_id": "PW-CI-PLUS-1.1", "new_key": "PW-CI-PLUS@2#PW-CI-PLUS-1.1",
     "old_key": "PW-CI-PLUS@1#PW-CI-PLUS-1.1", "change": "changed"},
    {"clause_id": "PW-CI-PLUS-5.2", "new_key": "PW-CI-PLUS@2#PW-CI-PLUS-5.2",
     "old_key": "PW-CI-PLUS@1#PW-CI-PLUS-5.2", "change": "changed"},
    {"clause_id": "PW-CI-PLUS-5.5", "new_key": "PW-CI-PLUS@2#PW-CI-PLUS-5.5",
     "old_key": None, "change": "added"},
]  # fmt: skip
LINKED = [
    {"clause_key": "PW-CI-PLUS@1#PW-CI-PLUS-5.2", "relation": "EXCLUDES",
     "concept": "PreExistingCondition"},
    {"clause_key": "PW-CI-PLUS@2#PW-CI-PLUS-5.2", "relation": "EXCLUDES",
     "concept": "PreExistingCondition"},
    {"clause_key": "PW-CI-PLUS@2#PW-CI-PLUS-5.5", "relation": "EXCLUDES",
     "concept": "HazardousActivity"},
    {"clause_key": "PW-CI-PLUS@2#PW-CI-PLUS-5.3", "relation": "EXCLUDES",
     "concept": "SubstanceMisuse"},  # an unchanged exclusion
]  # fmt: skip


def _ctx(diff: list | None = None, scope: list[str] | None = None) -> GraphContext:
    ctx = GraphContext(Resolution("q"), scope=scope or [])
    ctx.diff = diff or []
    return ctx


def test_a_diff_with_an_exclusion_cue_pins_only_changed_exclusions_in_both_versions() -> None:
    pins = choose_pins(_ctx(DIFF), ("EXCLUDES",), LINKED)
    assert list(pins) == ["PW-CI-PLUS@2#PW-CI-PLUS-5.2", "PW-CI-PLUS@1#PW-CI-PLUS-5.2",
                          "PW-CI-PLUS@2#PW-CI-PLUS-5.5"]  # fmt: skip
    assert pins["PW-CI-PLUS@2#PW-CI-PLUS-5.5"].startswith("added between versions")
    assert "EXCLUDES PreExistingCondition" in pins["PW-CI-PLUS@1#PW-CI-PLUS-5.2"]


def test_a_diff_without_a_cue_pins_every_changed_clause() -> None:
    assert len(choose_pins(_ctx(DIFF), (), [])) == 5  # 1.1 ×2, 5.2 ×2, 5.5


def test_without_a_diff_the_linked_clauses_are_the_pins() -> None:
    pins = choose_pins(_ctx(), ("EXCLUDES",), LINKED[:1])
    assert pins == {"PW-CI-PLUS@1#PW-CI-PLUS-5.2": "EXCLUDES PreExistingCondition"}


def test_pins_come_first_then_the_rest_by_score_and_every_hit_is_tagged() -> None:
    hits = [hit("A@1#A-1", 0.9), hit("A@1#A-2", 0.8), hit("A@1#A-3", 0.7)]
    ordered = order_hits(hits, {"A@1#A-3": "why"})
    assert [h["clause_id"] for h in ordered] == ["A-3", "A-1", "A-2"]
    assert [h["source"] for h in ordered] == ["graph", "vector", "vector"]


def test_the_scoped_query_is_read_only_filters_by_scope_and_uses_exact_cosine() -> None:
    q = scoped_search_cypher("bge-m3")
    assert "v.key IN $scope" in q and "vector.similarity.cosine(c.emb_bge_m3, $vector)" in q
    assert not any(w in q.upper() for w in ("CREATE", "MERGE", "SET ", "DELETE"))


class Embedder:
    model = "bge-m3"

    def embed_query(self, text: str) -> list[float]:
        return [0.1, 0.2]


class FakeDriver:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    def execute_query(self, query: str, parameters_=None, **_: Any):
        self.calls.append((query, parameters_ or {}))
        if query == scoped_search_cypher("bge-m3"):
            return [hit("PW-X@1#PW-X-2.2", 0.95), hit("PW-X@1#PW-X-2.1", 0.90),
                    hit("PW-X@1#PW-X-4.1", 0.85)], None, None  # fmt: skip
        if query == hy.CONCEPT_NAMES:
            return [{"name": "DisabilityDefinition"}, {"name": "Policy"}], None, None
        if query == hy.LINKED_CLAUSES:
            return [{"clause_key": "PW-X@1#PW-X-2.1", "relation": "DEFINES",
                     "concept": "OwnOccupation"}], None, None  # fmt: skip
        if "VECTOR INDEX" in query:
            return [hit("BR-X@1#BR-X-1.1", 0.99)], None, None
        return [], None, None


def test_scoped_retrieval_pins_by_relation_and_concept() -> None:
    ctx = _ctx(scope=["PW-X@1"])
    ctx.resolution = Resolution("Which disability definition applies to policy POL00333?",
                                policies=("POL00333",))  # fmt: skip
    driver = FakeDriver()
    ret = hybrid_retrieve(driver, "db", Embedder(), ctx, fetch=2)
    assert ret.mode == "scoped" and ret.cues == ("DEFINES",)
    assert ret.concepts == ("DisabilityDefinition",)
    assert [h["clause_id"] for h in ret.hits] == ["PW-X-2.1", "PW-X-2.2"]  # pin first, budget 2
    linked_params = next(p for q, p in driver.calls if q == hy.LINKED_CLAUSES)
    assert linked_params["concepts"] == ["DisabilityDefinition"]
    assert not any("VECTOR INDEX" in q for q, _ in driver.calls)  # the index is not used


def test_no_scope_falls_back_to_the_baseline_index_search() -> None:
    driver = FakeDriver()
    ret = hybrid_retrieve(driver, "db", Embedder(), _ctx(), fetch=5)
    assert ret.mode == "fallback" and ret.pins == {}
    assert [h["source"] for h in ret.hits] == ["vector"]
    assert "VECTOR INDEX" in driver.calls[0][0]


def test_comparison_report_shows_both_systems_and_the_pins() -> None:
    case = EvalCase("GQ-016#1", "GQ-016", "Which definition applies to POL00333?", "document",
                    False, evidence=("PW-X@1#PW-X-2.1",))  # fmt: skip
    base = score_case(case, [hit("PW-X@2#PW-X-2.1", 0.9)])
    ret = hy.HybridRetrieval(case.question, "scoped", [hit("PW-X@1#PW-X-2.1", 0.8)],
                             ["PW-X@1"], {"PW-X@1#PW-X-2.1": "DEFINES OwnOccupation"},
                             ("DEFINES",), ())  # fmt: skip
    ctx = _ctx(scope=["PW-X@1"])
    report = render_comparison([CaseComparison(base, score_case(case, ret.hits), ctx, ret)],
                               "bge-m3", 20)  # fmt: skip
    assert "| GQ-016#1 | scoped | PW-X@1 | 1 | 0 | miss → 1 | 0.00 → 1.00 |" in report
    assert "Pinned `PW-X@1#PW-X-2.1`: DEFINES OwnOccupation" in report
