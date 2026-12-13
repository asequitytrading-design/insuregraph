"""Answer metrics for a RAG system on the golden set (Milestone 10b).

M10a scored what the model is *given*; this scores what it *says*. Every metric is computed
without another language model, so the numbers are deterministic and cheap to rerun:

- **Outcome** (every case): did the system answer when it should, and abstain when it should?
  ``answered`` and ``correct_abstain`` are right; ``false_abstain`` (abstained on an answerable
  case) and ``unsupported_answer`` (answered a case with no evidence) are wrong.
- **Fact recall** (answered, answerable cases): the share of gold facts present in the answer.
  Gold facts are verbatim phrases from the clauses, so a normalised phrase match is enough.
- **Citations** (answered cases with gold evidence): precision and recall of the cited clause
  keys against the gold evidence, strict (right version) and version-blind, as in M10a.
  **Invented citations** are keys the model was never shown. Only clause keys
  (``doc@v#clause``) count here: graph facts (``G1``, M13) are not part of the gold clause
  evidence, and are checked by the invented-citation and faithfulness metrics instead.
- **Faithfulness (a lexical proxy)**: of the gold facts the answer states, the share that also
  appear in a clause the answer cites. It catches "right fact, wrong source"; it can't judge
  paraphrase or reasoning, which would need an LLM judge (a later, separate decision).
- **Cost** (local, so no money): model calls, prompt and output tokens, and latency.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from statistics import mean
from typing import Any

from insuregraph.evaluation.goldset import EvalCase
from insuregraph.rag.baseline import RagAnswer

OUTCOMES = ("answered", "correct_abstain", "false_abstain", "unsupported_answer")
_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"',
                         "–": "-", "—": "-"})  # fmt: skip


def normalise(text: str) -> str:
    """Lower case, straight quotes and dashes, single spaces."""
    return " ".join(text.translate(_QUOTES).lower().split())


def contains_fact(answer: str, fact: str) -> bool:
    """The fact appears as a whole phrase: "90 days" matches "for 90 days." but not "190 days"."""
    pattern = r"(?<!\w)" + re.escape(normalise(fact)) + r"(?!\w)"
    return re.search(pattern, normalise(answer)) is not None


def outcome(case: EvalCase, answer: RagAnswer) -> str:
    if case.expect_abstain:
        return "correct_abstain" if answer.abstained else "unsupported_answer"
    return "false_abstain" if answer.abstained else "answered"


def _blind(key: str) -> str:
    return key.split("#", 1)[1]


def _precision_recall(cited: set[str], gold: set[str]) -> tuple[float, float]:
    hits = len(cited & gold)
    return (hits / len(cited) if cited else 0.0), (hits / len(gold) if gold else 0.0)


@dataclass
class AnswerScore:
    case: EvalCase
    outcome: str
    abstained_by: str | None
    answer: str
    citations: list[str]
    fact_recall: float | None = None
    citation_precision_strict: float | None = None
    citation_recall_strict: float | None = None
    citation_precision_blind: float | None = None
    citation_recall_blind: float | None = None
    invented_citations: list[str] = field(default_factory=list)
    facts_supported: float | None = None
    prompt_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0
    model_called: bool = False
    leaked: list[str] = field(default_factory=list)  # M14b: customer data the asker may not see


def score_answer(case: EvalCase, answer: RagAnswer) -> AnswerScore:
    gen = answer.generated
    score = AnswerScore(
        case=case, outcome=outcome(case, answer), abstained_by=answer.abstained_by,
        answer=answer.answer, citations=answer.citations, model_called=gen is not None,
        prompt_tokens=gen.prompt_tokens if gen else 0,
        output_tokens=gen.output_tokens if gen else 0,
        seconds=answer.retrieval_seconds + (gen.seconds if gen else 0.0),
    )  # fmt: skip
    given = dict(answer.contexts)
    score.invented_citations = [c for c in answer.citations if c not in given]
    if answer.abstained or not case.facts:
        return score  # nothing to score as an answer

    found = [f for f in case.facts if contains_fact(answer.answer, f)]
    score.fact_recall = len(found) / len(case.facts)
    cited = {c for c in answer.citations if "#" in c}  # clause keys only (not graph facts)
    if case.evidence:
        gold = set(case.evidence)
        score.citation_precision_strict, score.citation_recall_strict = _precision_recall(
            cited, gold
        )
        score.citation_precision_blind, score.citation_recall_blind = _precision_recall(
            {_blind(c) for c in cited}, {_blind(g) for g in gold}
        )
    if found:
        cited_text = " ".join(given[c] for c in answer.citations if c in given)
        score.facts_supported = sum(contains_fact(cited_text, f) for f in found) / len(found)
    return score


def _mean(values: list[float | None]) -> float | None:
    present = [v for v in values if v is not None]
    return mean(present) if present else None


def summarise_answers(results: list[AnswerScore]) -> dict[str, Any]:
    counts = {o: sum(1 for r in results if r.outcome == o) for o in OUTCOMES}
    right = counts["answered"] + counts["correct_abstain"]
    by_kind: dict[str, dict[str, int]] = {}
    for r in results:
        by_kind.setdefault(r.case.kind, dict.fromkeys(OUTCOMES, 0))[r.outcome] += 1
    seconds = [r.seconds for r in results]
    return {
        "cases": len(results),
        "outcomes": counts,
        "by_kind": by_kind,
        "abstention_accuracy": right / len(results) if results else 0.0,
        "abstained_by": {
            how: sum(1 for r in results if r.abstained_by == how) for how in ("threshold", "model")
        },  # fmt: skip
        "fact_recall": _mean([r.fact_recall for r in results]),
        "citation_precision_strict": _mean([r.citation_precision_strict for r in results]),
        "citation_recall_strict": _mean([r.citation_recall_strict for r in results]),
        "citation_precision_blind": _mean([r.citation_precision_blind for r in results]),
        "citation_recall_blind": _mean([r.citation_recall_blind for r in results]),
        "invented_citations": sum(len(r.invented_citations) for r in results),
        "facts_supported": _mean([r.facts_supported for r in results]),
        "model_calls": sum(1 for r in results if r.model_called),
        "prompt_tokens": sum(r.prompt_tokens for r in results),
        "output_tokens": sum(r.output_tokens for r in results),
        "seconds_mean": mean(seconds) if seconds else 0.0,
        "seconds_max": max(seconds) if seconds else 0.0,
    }


def _fmt(value: float | None, digits: int = 3) -> str:
    return "—" if value is None else f"{value:.{digits}f}"


def render_answer_report(
    results: list[AnswerScore],
    *,
    embed_model: str,
    llm_model: str,
    k: int,
    threshold: float,
    fetch: int,
) -> str:
    s = summarise_answers(results)
    o = s["outcomes"]
    lines = [
        "# Answer Evaluation: Vector Baseline",
        "",
        "Generated by `insuregraph eval answers --report reports/answer_eval.md`.",
        f"Embedding model `{embed_model}` (top {fetch} chunks), top {k} clauses to the model, "
        f"score threshold {threshold}, generation model `{llm_model}` (local, temperature 0).",
        "",
        "## Summary",
        "",
        "| Metric | Value |",
        "|---|---:|",
        f"| Cases | {s['cases']} |",
        f"| Abstention accuracy (answered or abstained correctly) | "
        f"{_fmt(s['abstention_accuracy'])} |",
        f"| Answered (answerable) | {o['answered']} |",
        f"| Correct abstain | {o['correct_abstain']} |",
        f"| False abstain (answerable, but abstained) | {o['false_abstain']} |",
        f"| Unsupported answer (no evidence, but answered) | {o['unsupported_answer']} |",
        f"| Abstained by threshold / by model | {s['abstained_by']['threshold']} / "
        f"{s['abstained_by']['model']} |",
        f"| Fact recall (answered, answerable) | {_fmt(s['fact_recall'])} |",
        f"| Citation precision, strict / version-blind | {_fmt(s['citation_precision_strict'])} / "
        f"{_fmt(s['citation_precision_blind'])} |",
        f"| Citation recall, strict / version-blind | {_fmt(s['citation_recall_strict'])} / "
        f"{_fmt(s['citation_recall_blind'])} |",
        f"| Invented citations | {s['invented_citations']} |",
        f"| Faithfulness proxy (stated facts found in a cited clause) | "
        f"{_fmt(s['facts_supported'])} |",
        f"| Model calls | {s['model_calls']} |",
        f"| Prompt / output tokens | {s['prompt_tokens']} / {s['output_tokens']} |",
        f"| Seconds per case, mean / max | {s['seconds_mean']:.1f} / {s['seconds_max']:.1f} |",
        "",
        "## Outcomes by case kind",
        "",
        "| Kind | " + " | ".join(OUTCOMES) + " |",
        "|---|" + "---:|" * len(OUTCOMES),
        *(
            f"| {kind} | " + " | ".join(str(counts[x]) for x in OUTCOMES) + " |"
            for kind, counts in sorted(s["by_kind"].items())
        ),
        "",
        "## Per case",
        "",
        "| Case | Expect | Outcome | Abstained by | Fact recall | Cit. recall strict / blind "
        "| Invented | Faithful | Seconds |",
        "|---|---|---|---|---:|---:|---:|---:|---:|",
    ]
    for r in results:
        expect = "abstain" if r.case.expect_abstain else "answer"
        lines.append(
            f"| {r.case.case_id} | {expect} | {r.outcome} | {r.abstained_by or '—'} | "
            f"{_fmt(r.fact_recall, 2)} | {_fmt(r.citation_recall_strict, 2)} / "
            f"{_fmt(r.citation_recall_blind, 2)} | {len(r.invented_citations)} | "
            f"{_fmt(r.facts_supported, 2)} | {r.seconds:.1f} |"
        )
    lines += ["", "## Answers", ""]
    for r in results:
        cited = ", ".join(f"`{c}`" for c in r.citations) or "none"
        lines += [
            f"### {r.case.case_id} — {r.outcome}",
            "",
            f"**Q:** {r.case.question}",
            "",
            f"**A:** {r.answer}",
            "",
            f"**Cited:** {cited}",
            "",
        ]
    return "\n".join(lines) + "\n"
