"""Tests for the LLM extractor (Milestone 11, step 3: approach A). The model is a fake."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from insuregraph.extraction.clauses import ClauseRecord
from insuregraph.extraction.llm import LlmExtractor, build_schema, parse_extraction
from insuregraph.extraction.model import (
    ConceptLink,
    Extraction,
    ProductLink,
    ReviewItem,
    load_extraction,
    save_extraction,
)
from insuregraph.rag.generate import GenerationError

VOCAB = frozenset({"Claim", "OwnOccupation", "proposed:WaitingPeriod"})
NAMES = {"PR_TERM20": "Term Life 20", "PR_CI_PLUS": "Critical Illness Plus"}


def record(products=("PR_CI_PLUS",), key="X@1#X-2.3") -> ClauseRecord:
    return ClauseRecord(key=key, doc_type="policy_wording", products=tuple(products),
                        section_title="Definitions", title="Waiting period",
                        body="No benefit is payable within 90 days.")  # fmt: skip


def reply(concepts=(), other=(), products=()) -> str:
    return json.dumps({
        "concepts": [{"concept": c, "relation": r} for c, r in concepts],
        "other": [{"name": n, "relation": r, "reason": why} for n, r, why in other],
        "products": list(products),
    })  # fmt: skip


class FakeChat:
    def __init__(self, *raws: str) -> None:
        self.raws, self.calls = list(raws), []

    def __call__(self, messages, schema):
        self.calls.append((messages, schema))
        return self.raws.pop(0), {"prompt_eval_count": 100, "eval_count": 10}


# ---- the schema closes the vocabulary --------------------------------------------------------


def test_schema_enumerates_the_vocabulary_relations_and_the_documents_products() -> None:
    schema = build_schema(VOCAB, ("PR_TERM20", "PR_CI_PLUS"))
    item = schema["properties"]["concepts"]["items"]["properties"]
    assert set(item["concept"]["enum"]) == set(VOCAB)
    assert set(item["relation"]["enum"]) == {"DEFINES", "EXCLUDES", "MENTIONS"}
    assert set(schema["properties"]["products"]["items"]["enum"]) == {"PR_TERM20", "PR_CI_PLUS"}


# ---- parsing ----------------------------------------------------------------------------------


def test_parse_turns_the_reply_into_links() -> None:
    raw = reply(concepts=[("proposed:WaitingPeriod", "DEFINES")])
    concepts, review, products = parse_extraction(raw, record(), VOCAB)
    assert concepts == {ConceptLink("X@1#X-2.3", "proposed:WaitingPeriod", "DEFINES")}
    assert review == [] and products == set()


def test_an_other_concept_goes_to_the_review_list_never_to_the_links() -> None:
    raw = reply(other=[("DeferredPeriod", "DEFINES", "not in the list")])
    concepts, review, _ = parse_extraction(raw, record(), VOCAB)
    assert concepts == set()
    assert review == [ReviewItem("X@1#X-2.3", "other", "DeferredPeriod",
                                 "DEFINES: not in the list")]  # fmt: skip


def test_a_concept_outside_the_vocabulary_is_never_accepted_silently() -> None:
    # the schema forbids it; if a model returns one anyway, it is reviewed, not linked
    concepts, review, _ = parse_extraction(
        reply(concepts=[("Banana", "MENTIONS")]), record(), VOCAB
    )
    assert concepts == set() and review[0].kind == "other" and review[0].value == "Banana"


@pytest.mark.parametrize(
    "raw", ["not json", '{"concepts": []}', reply(concepts=[("Claim", "LIKES")])]
)
def test_output_off_the_schema_raises(raw: str) -> None:
    with pytest.raises(GenerationError):
        parse_extraction(raw, record(), VOCAB)


# ---- the extractor ----------------------------------------------------------------------------


def test_single_product_documents_take_the_catalog_product() -> None:
    chat = FakeChat(reply(concepts=[("Claim", "MENTIONS")], products=["PR_TERM20"]))
    e = LlmExtractor(chat).extract([record()], VOCAB)
    assert e.products == {ProductLink("X@1#X-2.3", "PR_CI_PLUS")}  # the model's answer is ignored


def test_shared_documents_take_the_models_products_or_all_when_it_names_none() -> None:
    shared = ("PR_TERM20", "PR_CI_PLUS")
    chat = FakeChat(reply(products=["PR_CI_PLUS"]), reply(products=[]))
    e = LlmExtractor(chat).extract([record(shared, "S@1#S-1"), record(shared, "S@1#S-2")], VOCAB)
    assert {(lk.clause, lk.product_id) for lk in e.products} == {
        ("S@1#S-1", "PR_CI_PLUS"), ("S@1#S-2", "PR_TERM20"), ("S@1#S-2", "PR_CI_PLUS"),
    }  # fmt: skip


def test_the_prompt_shows_the_clause_and_one_call_is_made_per_clause() -> None:
    chat = FakeChat(reply(), reply())
    ex = LlmExtractor(chat)
    ex.extract([record(key="A@1#A-1"), record(key="A@1#A-2")], VOCAB)
    assert len(chat.calls) == 2
    user = chat.calls[0][0][-1]["content"]
    assert "Waiting period" in user and "90 days" in user and "Definitions" in user
    assert ex.stats == {"calls": 2, "prompt_tokens": 200, "output_tokens": 20}


# ---- saving for step 4 ------------------------------------------------------------------------


def test_an_extraction_round_trips_through_json(tmp_path: Path) -> None:
    e = Extraction(
        {ConceptLink("A@1#A-1", "Claim", "MENTIONS")}, {ProductLink("A@1#A-1", "PR_TERM20")},
        [ReviewItem("A@1#A-1", "other", "X", "why", ("Claim",), 0.4)],
    )  # fmt: skip
    path = tmp_path / "e.json"
    save_extraction(e, path, method="llm")
    assert load_extraction(path) == e
    assert json.loads(path.read_text())["method"] == "llm"
