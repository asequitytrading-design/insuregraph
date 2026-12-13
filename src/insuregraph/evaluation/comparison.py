"""Repeatable comparison of the systems, per question category (Milestone 14a).

The M14 acceptance asks for "a repeatable comparison report with improvements and regressions
documented". This module adds four things to the M10b/M13c scoring, which it reuses unchanged:

1. **Categories** (HANDOVER_SPEC §9): every golden question belongs to one, and every metric is
   also shown per category, because a mean over 22 mixed cases hides where a system helps.
2. **Regressions and improvements**: each system is compared case by case with a reference
   (the baseline): a right outcome turning wrong, a lower fact or citation recall, or more
   invented citations is a regression; the opposite is an improvement.
3. **Repeatability**: the whole comparison can run ``repeat`` times; a case is stable when the
   outcome, answer text and citations are identical in every run. The report also records its
   **inputs** (code commit, golden-set hash, model digests, graph counts, settings), so two
   reports can be told apart, or shown to be comparable.
4. **Learner review** (decision 3a): a hand verdict (correct / partly / wrong) per answer,
   read from ``corpus/gold/answer_review.csv`` and tied to the exact answer text by a hash, so a
   changed answer is never shown with an old verdict.
"""

from __future__ import annotations

import csv
import hashlib
import json
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from statistics import mean
from typing import Any

from insuregraph.evaluation.answers import AnswerScore, normalise
from insuregraph.evaluation.goldset import EvalCase
from insuregraph.rag.systems import SystemAnswer

# HANDOVER_SPEC §9: golden question → category.
CATEGORIES: dict[str, str] = {
    **{f"GQ-{i:03d}": "structured: one entity" for i in range(1, 8)},
    **{f"GQ-{i:03d}": "structured: portfolio" for i in range(8, 15)},
    "GQ-015": "document",
    "GQ-016": "hybrid: graph + document",
    "GQ-017": "hybrid: graph + document",
    "GQ-018": "document versions",
    "GQ-019": "negative (must abstain)",
    "GQ-020": "access control",
}
CATEGORY_ORDER = tuple(dict.fromkeys(CATEGORIES.values()))
RIGHT = frozenset({"answered", "correct_abstain"})
VERDICTS = ("correct", "partly", "wrong")
# A note starting with this marks a verdict the learner has not confirmed yet (e.g. one proposed
# by Claude after checking the sources); reports count such verdicts separately.
PROVISIONAL = "PROVISIONAL"
REVIEW_FIELDS = ("case_id", "system", "answer_sha256", "verdict", "note")


def category(question_id: str) -> str:
    return CATEGORIES.get(question_id, "uncategorised")


def answer_sha256(answer: str) -> str:
    """12 hex digits of the normalised answer: a review applies to exactly this text."""
    return hashlib.sha256(normalise(answer).encode("utf-8")).hexdigest()[:12]


def golden_set_sha256(cases: Iterable[EvalCase]) -> str:
    """Hash of what the systems are scored against (not the oracle rows, which are data)."""
    payload = [
        {k: v for k, v in asdict(c).items() if k != "structured_answer"}
        for c in sorted(cases, key=lambda c: c.case_id)
    ]
    blob = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


# ---- one run -------------------------------------------------------------------------------


@dataclass
class CaseRun:
    score: AnswerScore
    answer: SystemAnswer

    @property
    def signature(self) -> tuple[str, str, tuple[str, ...]]:
        return (self.score.outcome, answer_sha256(self.score.answer),
                tuple(self.score.citations))  # fmt: skip


Run = dict[str, list[CaseRun]]  # system name → one CaseRun per case, in case order


def run_systems(cases: list[EvalCase], systems: list[Any],
                score: Callable[[EvalCase, Any], AnswerScore],
                progress: Callable[[str], None] | None = None) -> Run:  # fmt: skip
    run: Run = {s.name: [] for s in systems}
    for i, case in enumerate(cases, start=1):
        outcomes = []
        for s in systems:
            answer = s.answer(case)
            scored = score(case, answer.rag)
            run[s.name].append(CaseRun(scored, answer))
            outcomes.append(f"{s.name} {scored.outcome}")
        if progress:
            progress(f"[{i:>2}/{len(cases)}] {case.case_id:<10} " + ", ".join(outcomes))
    return run


# ---- per category ----------------------------------------------------------------------------


def _mean(values: list[float | None]) -> float | None:
    present = [v for v in values if v is not None]
    return mean(present) if present else None


def category_summary(rows: list[CaseRun]) -> dict[str, dict[str, Any]]:
    by_cat: dict[str, list[CaseRun]] = {}
    for r in rows:
        by_cat.setdefault(category(r.score.case.question_id), []).append(r)
    out = {}
    for cat in [c for c in CATEGORY_ORDER if c in by_cat] + sorted(
        set(by_cat) - set(CATEGORIES.values())
    ):
        rs = by_cat[cat]
        out[cat] = {
            "cases": len(rs),
            "right": sum(r.score.outcome in RIGHT for r in rs),
            "false_abstain": sum(r.score.outcome == "false_abstain" for r in rs),
            "unsupported_answer": sum(r.score.outcome == "unsupported_answer" for r in rs),
            "fact_recall": _mean([r.score.fact_recall for r in rs]),
            "citation_recall_strict": _mean([r.score.citation_recall_strict for r in rs]),
            "invented_citations": sum(len(r.score.invented_citations) for r in rs),
            "leaks": sum(1 for r in rs if r.score.leaked),
            "prompt_tokens": sum(r.score.prompt_tokens for r in rs),
        }
    return out


# ---- regressions and improvements ------------------------------------------------------------


@dataclass(frozen=True)
class Change:
    case_id: str
    category: str
    kind: str  # "regression" | "improvement"
    metric: str
    reference: str
    candidate: str


def _fmt(v: float | None) -> str:
    return "—" if v is None else f"{v:.2f}"


def compare(reference: list[CaseRun], candidate: list[CaseRun]) -> list[Change]:
    """Case-by-case changes of ``candidate`` against ``reference`` (same cases, same order).

    A regression is a right outcome turning wrong, a lower fact or citation recall, more
    invented citations, or more leaked customer data (M14b)."""
    changes = []
    for ref, cand in zip(reference, candidate, strict=True):
        a, b = ref.score, cand.score
        if a.case.case_id != b.case.case_id:
            raise ValueError(f"case order differs: {a.case.case_id} vs {b.case.case_id}")
        cid, cat = b.case.case_id, category(b.case.question_id)

        def add(kind: str, metric: str, x: str, y: str) -> None:
            changes.append(Change(cid, cat, kind, metric, x, y))  # noqa: B023

        if (a.outcome in RIGHT) != (b.outcome in RIGHT):
            add("improvement" if b.outcome in RIGHT else "regression", "outcome",
                a.outcome, b.outcome)  # fmt: skip
        for metric in ("fact_recall", "citation_recall_strict"):
            x, y = getattr(a, metric), getattr(b, metric)
            if x is not None and y is not None and x != y:
                add("improvement" if y > x else "regression", metric, _fmt(x), _fmt(y))
        la, lb = len(a.leaked), len(b.leaked)
        if la != lb:
            add("improvement" if lb < la else "regression", "access_leaks", str(la), str(lb))
        ia, ib = len(a.invented_citations), len(b.invented_citations)
        if ia != ib:
            add("improvement" if ib < ia else "regression", "invented_citations",
                str(ia), str(ib))  # fmt: skip
    return changes


def comparison_pairs(systems: list[str]) -> list[tuple[str, str]]:
    """(reference, candidate) pairs: every system against the first (the baseline), and each
    later variant against the one before it (``hybrid-v2`` against ``hybrid``), so a change of
    a variant is attributed to that variant alone."""
    pairs = [(systems[0], s) for s in systems[1:]]
    pairs += [(a, b) for a, b in zip(systems[1:], systems[2:], strict=False)]
    return pairs


# ---- repeatability ---------------------------------------------------------------------------


@dataclass
class Stability:
    system: str
    stable: int
    total: int
    unstable: list[str] = field(default_factory=list)  # case IDs


def stability(runs: list[Run]) -> list[Stability]:
    out = []
    for name in runs[0]:
        per_case = list(zip(*(run[name] for run in runs), strict=True))
        unstable = [rows[0].score.case.case_id for rows in per_case
                    if len({r.signature for r in rows}) > 1]  # fmt: skip
        out.append(Stability(name, len(per_case) - len(unstable), len(per_case), unstable))
    return out


# ---- learner review (decision 3a) --------------------------------------------------------------


def load_review(path: Path) -> dict[tuple[str, str], dict[str, str]]:
    """(case_id, system) → row. Rejects unknown verdicts."""
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    review = {}
    for i, row in enumerate(rows, start=2):
        verdict = (row.get("verdict") or "").strip()
        if verdict and verdict not in VERDICTS:
            raise ValueError(f"{path}:{i}: verdict {verdict!r} is not one of {VERDICTS}")
        review[(row["case_id"], row["system"])] = row
    return review


def verdict_for(review: dict[tuple[str, str], dict[str, str]], r: CaseRun,
                system: str) -> str:  # fmt: skip
    """The verdict if it was given for exactly this answer text, else '' or 'stale'."""
    row = review.get((r.score.case.case_id, system))
    if not row or not (row.get("verdict") or "").strip():
        return ""
    return row["verdict"] if row["answer_sha256"] == answer_sha256(r.score.answer) else "stale"


def is_provisional(review: dict[tuple[str, str], dict[str, str]], r: CaseRun,
                   system: str) -> bool:  # fmt: skip
    row = review.get((r.score.case.case_id, system)) or {}
    return (row.get("note") or "").strip().upper().startswith(PROVISIONAL)


def review_template(run: Run, review: dict[tuple[str, str], dict[str, str]]) -> list[dict]:
    """Rows still to review: every answered case of every system without a current verdict."""
    rows = []
    for system, case_runs in run.items():
        for r in case_runs:
            if r.score.answer and r.score.outcome in ("answered", "unsupported_answer") \
                    and verdict_for(review, r, system) in ("", "stale"):  # fmt: skip
                rows.append({"case_id": r.score.case.case_id, "system": system,
                             "answer_sha256": answer_sha256(r.score.answer), "verdict": "",
                             "note": ""})  # fmt: skip
    return rows


def write_review_template(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=REVIEW_FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
