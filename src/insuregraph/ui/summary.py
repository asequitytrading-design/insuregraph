"""LLM summary of an answer's evidence, and a rule-based fabrication check (test UI).

The evaluated answer is short and structured. A **summary** is a second, separate model call on
**exactly the evidence the answer was given**: fluent prose, which is where language models are
most tempted to add things. The **fact check** then tests the summary against that evidence,
sentence by sentence, without another model (an LLM judge would bring its own errors):

1. every sentence must carry citations in brackets, ``[G2]`` or ``[PW-DIS-OWN@1#PW-DIS-OWN-2.1]``;
   a sentence without one is **unsupported**; a key that was never given is **invented**;
2. every *checkable value* in a sentence is looked up: IDs (``POL00333``), dates, money,
   percentages, other numbers, and status words (``ACTIVE``). Found in the evidence the sentence
   cites → **supported**; found only in other evidence that was given → **wrong citation**;
   found in no evidence → **not in evidence** (fabricated or computed by the model).

What it cannot see: a wrong claim made in words without a number, ID or status ("it covers all
occupations"). Those need a person reading the evidence, which the UI shows next to it.

Not part of the evaluated pipeline: the measured answers are unchanged (``rag.systems``).
"""

from __future__ import annotations

import re
from typing import Any

from insuregraph.rag.generate import INSUFFICIENT, Generated

SUMMARY_PROMPT = (
    "You summarise insurance evidence for a reader. Use only the evidence below: graph facts "
    "(keys like G1) and policy clauses (keys like PW-DIS-OWN@1#PW-DIS-OWN-2.1).\n"
    "Write 2 to 5 sentences that answer the question and summarise what the relevant evidence "
    "says. End every sentence with the keys it relies on in square brackets, for example "
    "[G2] or [G5][PW-DIS-OWN@1#PW-DIS-OWN-2.1]. Do not add facts, numbers or dates that are not "
    "in the evidence, and do not calculate new numbers.\n"
    "Return JSON: put the summary in 'answer' and every key you used in 'citations'. If the "
    f"evidence does not answer the question, set answer to {INSUFFICIENT}, citations to [] and "
    "insufficient_evidence to true."
)

SENTENCE = re.compile(r"(?<=[.!?])(?:\s*\[[^\]]+\])*\s+(?=[A-Z0-9\"'(])")
BRACKETS = re.compile(r"\[([^\[\]]+)\]")
VALUE_PATTERNS = (  # order matters: longer, more specific values are masked first
    ("id", re.compile(r"\b(?:POL\d{5}|CUST\d{4}|CLM\d{5}|BEN\d{5}|PR_[A-Z0-9_]*[A-Z0-9])\b")),
    ("date", re.compile(r"\b\d{4}-\d{2}-\d{2}\b")),
    ("money", re.compile(r"\bINR\s?\d[\d,]*(?:\.\d+)?\b")),
    ("percent", re.compile(r"\b\d+(?:\.\d+)?\s?%")),
    ("status", re.compile(r"\b(?!INR\b|INSUFFICIENT_EVIDENCE\b)[A-Z]{4,}(?:_[A-Z]+)*\b")),
    ("number", re.compile(r"\b\d[\d,]*(?:\.\d+)?\b")),
)


def summarise(chat: Any, question: str, contexts: list[tuple[str, str]]) -> Generated:
    evidence = "\n\n".join(f"[{key}]\n{text}" for key, text in contexts)
    user = f"Evidence:\n\n{evidence}\n\nQuestion: {question}"
    return chat.generate(question, contexts, system=SUMMARY_PROMPT, user=user)


NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
NUMERIC = {"money", "percent", "number"}


def _numbers(text: str) -> set[float]:
    return {float(n.replace(",", "")) for n in NUMBER.findall(text)}


def values(text: str) -> list[tuple[str, str]]:
    """Checkable (kind, value) pairs in ``text``, citations removed first."""
    rest = BRACKETS.sub(" ", text)
    found = []
    for kind, pattern in VALUE_PATTERNS:
        for m in pattern.finditer(rest):
            found.append((kind, m.group(0).strip()))
        rest = pattern.sub(" ", rest)  # a date's digits are not checked again as numbers
    return found


def _contains(texts: list[str], kind: str, value: str) -> bool:
    """Numbers are compared as numbers (100% = 100.00%, but 10 is not part of 100, and
    17,368 is not 17,368.76); IDs, dates and status words as whole words."""
    if kind in NUMERIC:
        target = _numbers(value)
        return bool(target) and any(target <= _numbers(t) for t in texts)
    word = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(value)}(?![A-Za-z0-9_])")
    return any(word.search(t) for t in texts)


def fact_check(summary: str, contexts: list[tuple[str, str]]) -> dict[str, Any]:
    """Sentence-by-sentence check of ``summary`` against the evidence it was given."""
    given = dict(contexts)
    sentences = []
    for text in (s.strip() for s in SENTENCE.split(summary.strip())):
        if not text:
            continue
        keys = [k.strip() for group in BRACKETS.findall(text) for k in re.split(r"[,;]", group)
                if k.strip()]  # fmt: skip
        cited = [given[k] for k in keys if k in given]
        checks = []
        for kind, value in values(text):
            if _contains(cited, kind, value):
                status = "supported"
            elif _contains(list(given.values()), kind, value):
                status = "wrong citation"
            else:
                status = "not in evidence"
            checks.append({"kind": kind, "value": value, "status": status})
        if not keys:
            verdict = "unsupported"
        elif any(k not in given for k in keys):
            verdict = "invented citation"
        elif any(c["status"] == "not in evidence" for c in checks):
            verdict = "not in evidence"
        elif any(c["status"] == "wrong citation" for c in checks):
            verdict = "wrong citation"
        else:
            verdict = "supported" if checks else "cited (no values to check)"
        sentences.append({"text": text, "citations": keys,
                          "invented": [k for k in keys if k not in given],
                          "checks": checks, "verdict": verdict})  # fmt: skip
    counts: dict[str, int] = {}
    for s in sentences:
        counts[s["verdict"]] = counts.get(s["verdict"], 0) + 1
    return {"sentences": sentences, "counts": counts}
