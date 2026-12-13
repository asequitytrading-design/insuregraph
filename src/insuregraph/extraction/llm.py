"""Extractor A: a local LLM with a closed-vocabulary JSON schema (Milestone 11).

One call per clause to ``qwen3.5:9b`` through local Ollama (temperature 0, fixed seed). The JSON
schema's **enums are the closed vocabulary** and the three relations, so the model cannot write
a concept that isn't in the list (learner decision: closed vocabulary). A concept it thinks the
clause is about but which isn't listed goes in ``other``, and every ``other`` entry becomes a
**review item**, never a link (project rule: no silent best guess).

The relations are defined by their plain meaning, not tuned against the gold.

Products are decided the same way as by the rules extractor, so the two are comparable:
single-product documents take the catalog product; for shared documents the model chooses from
that document's products, and naming none means all of them.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from insuregraph.extraction.clauses import ClauseRecord
from insuregraph.extraction.model import ConceptLink, Extraction, ProductLink, ReviewItem
from insuregraph.extraction.rules import concept_terms
from insuregraph.rag.generate import GenerationError, ollama_chat_json

RELATIONS = ("DEFINES", "EXCLUDES", "MENTIONS")
ChatFn = Callable[[list[dict[str, str]], dict[str, Any]], tuple[str, dict[str, Any]]]

SYSTEM_PROMPT = """You annotate clauses of fictional insurance documents for a test system.
For the clause given, list the concepts from the allowed list that the clause DEFINES, EXCLUDES or
MENTIONS:
- DEFINES: the clause states what the concept means or how it is determined.
- EXCLUDES: the clause removes cover for the concept (it is not paid for or not covered).
- MENTIONS: the clause refers to the concept as part of what it says, without defining or
  excluding it.
Rules:
1. Use only concept names from the allowed list, exactly as written. A concept the clause is
   clearly about that is not in the list goes in "other" with a short reason; never force it onto
   a wrong list entry.
2. Give each concept at most once, with the single best relation.
3. Administrative text (notices, document scope, contract formalities) may have no concepts:
   return empty lists.
4. "products": for a document covering several products, the products this clause applies to
   (an empty list if it applies to all of them).

Allowed concepts (name — meaning):
{vocabulary}"""


def build_schema(vocabulary: Iterable[str], products: Iterable[str]) -> dict[str, Any]:
    relation = {"type": "string", "enum": list(RELATIONS)}
    return {
        "type": "object",
        "properties": {
            "concepts": {"type": "array", "items": {
                "type": "object",
                "properties": {"concept": {"type": "string", "enum": sorted(vocabulary)},
                               "relation": relation},
                "required": ["concept", "relation"],
            }},
            "other": {"type": "array", "items": {
                "type": "object",
                "properties": {"name": {"type": "string"}, "relation": relation,
                               "reason": {"type": "string"}},
                "required": ["name", "relation", "reason"],
            }},
            "products": {"type": "array", "items": {"type": "string", "enum": list(products)}},
        },
        "required": ["concepts", "other", "products"],
    }  # fmt: skip


def system_prompt(vocabulary: Iterable[str]) -> str:
    terms = concept_terms(vocabulary)
    listing = "\n".join(f"- {c} — {terms[c][0]}" for c in sorted(terms))
    return SYSTEM_PROMPT.format(vocabulary=listing)


def user_prompt(record: ClauseRecord, product_names: dict[str, str] | None = None) -> str:
    lines = [
        f"Document type: {record.doc_type}",
        f"Section: {record.section_title}",
        f"Clause title: {record.title}",
        f"Clause text: {record.body}",
    ]
    if len(record.products) > 1:
        names = product_names or {}
        lines.append("Products of this document: " + ", ".join(
            f"{p} ({names[p]})" if p in names else p for p in record.products))  # fmt: skip
    return "\n".join(lines)


def parse_extraction(
    raw: str, record: ClauseRecord, vocabulary: Iterable[str]
) -> tuple[set[ConceptLink], list[ReviewItem], set[str]]:
    """The model's JSON as (concept links, review items, products). Off-schema output raises."""
    vocab = set(vocabulary)
    try:
        data = json.loads(raw)
        items, others, products = data["concepts"], data["other"], data["products"]
        if not all(isinstance(x, list) for x in (items, others, products)):
            raise TypeError("concepts, other and products must be lists")
        concepts: set[ConceptLink] = set()
        review: list[ReviewItem] = []
        for item in items:
            concept, relation = str(item["concept"]), str(item["relation"])
            if relation not in RELATIONS:
                raise ValueError(f"relation {relation!r}")
            if concept in vocab:
                concepts.add(ConceptLink(record.key, concept, relation))
            else:  # the schema forbids this; never accept it silently
                review.append(ReviewItem(record.key, "other", concept,
                                         f"{relation}: outside the vocabulary"))  # fmt: skip
        for item in others:
            review.append(ReviewItem(record.key, "other", str(item["name"]),
                                     f"{item['relation']}: {item['reason']}"))  # fmt: skip
        chosen = {str(p) for p in products} & set(record.products)
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        raise GenerationError(
            f"{record.key}: output does not follow the extraction schema: {raw[:200]!r}"
        ) from exc
    return concepts, review, chosen


def ollama_chat(url: str, model: str, timeout: float = 300.0) -> ChatFn:
    def chat(messages: list[dict[str, str]], schema: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        return ollama_chat_json(url, model, messages, schema, timeout)

    return chat


@dataclass
class LlmExtractor:
    chat: ChatFn
    product_names: dict[str, str] = field(default_factory=dict)
    progress: Callable[[int, int, str], None] | None = None
    stats: dict[str, int] = field(default_factory=dict)
    seconds: float = 0.0

    def extract(self, records: Iterable[ClauseRecord], vocabulary: Iterable[str]) -> Extraction:
        vocab = sorted(vocabulary)
        system = system_prompt(vocab)
        records = list(records)
        self.stats = {"calls": 0, "prompt_tokens": 0, "output_tokens": 0}
        result = Extraction()
        started = time.perf_counter()
        for i, record in enumerate(records, start=1):
            messages = [
                {"role": "system", "content": system},
                {"role": "user", "content": user_prompt(record, self.product_names)},
            ]
            raw, data = self.chat(messages, build_schema(vocab, record.products))
            self.stats["calls"] += 1
            self.stats["prompt_tokens"] += int(data.get("prompt_eval_count") or 0)
            self.stats["output_tokens"] += int(data.get("eval_count") or 0)
            concepts, review, products = parse_extraction(raw, record, vocab)
            result.concepts |= concepts
            result.review += review
            if len(record.products) == 1 or not products:
                products = set(record.products)  # the catalog, or "all of them"
            result.products |= {ProductLink(record.key, p) for p in products}
            if self.progress is not None:
                self.progress(i, len(records), record.key)
        self.seconds = time.perf_counter() - started
        return result
