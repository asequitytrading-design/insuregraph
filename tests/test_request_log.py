"""Tests for the M14c hardening: request log privacy, settings, status dates, service errors."""

from __future__ import annotations

import json
import logging
from datetime import date
from pathlib import Path

import pytest

from insuregraph import cli
from insuregraph.config import ConfigError, load_settings
from insuregraph.rag.baseline import RagAnswer
from insuregraph.rag.entities import Resolution
from insuregraph.rag.generate import Generated
from insuregraph.rag.graph_context import GraphContext
from insuregraph.rag.hybrid import HybridRetrieval
from insuregraph.rag.hybrid_answer import HybridAnswer
from insuregraph.rag.request_log import log_request, record

QUESTION = "Who is insured under policy POL00199 held by Aadhya Verma (CUST0001)?"
ANSWER = "Aadhya Verma (CUST0001)"


def _detail() -> HybridAnswer:
    ctx = GraphContext(Resolution(QUESTION, policies=("POL00199",), customers=("CUST0001",)))
    ctx.add("The insured person under POL00199 is Aadhya Verma (CUST0001)", "path")
    rag = RagAnswer(QUESTION, [("G1", ctx.facts[0].text)], [0.81], None,
                    Generated(ANSWER, ["G1"], False, prompt_tokens=420, seconds=1.5))  # fmt: skip
    return HybridAnswer(rag, ctx, HybridRetrieval(QUESTION, "scoped", []))


def test_the_log_line_counts_what_happened_without_question_answer_ids_or_names(caplog) -> None:
    detail = _detail()
    with caplog.at_level(logging.INFO, logger="insuregraph.rag.request"):
        line = log_request(system="hybrid-v2", principal_kind="customer", rag=detail.rag,
                           detail=detail, seconds=2.0, k=5, threshold=0.75)  # fmt: skip
    text = caplog.records[-1].getMessage()
    assert json.loads(text) == line
    for secret in ("POL00199", "CUST0001", "Aadhya", "Verma", "insured under"):
        assert secret not in text
    assert line["outcome"] == "answered" and line["entities"] == 2 and line["graph_facts"] == 1
    assert line["principal"] == "customer" and line["prompt_tokens"] == 420
    assert line["total_ms"] == 2000 and line["model_ms"] == 1500


def test_a_failed_request_is_logged_with_the_error_class_only() -> None:
    line = record(system="baseline", principal_kind="staff", seconds=0.1, k=5, threshold=0.75,
                  error=ConnectionError("Cannot reach Ollama for CUST0001"))  # fmt: skip
    assert line["outcome"] == "error" and line["error"] == "ConnectionError"
    assert "CUST0001" not in json.dumps(line)


# ---- settings -------------------------------------------------------------------------------


def test_rag_settings_default_to_the_m10_values() -> None:
    s = load_settings(env_file=None, environ={})
    assert (s.rag_k, s.rag_threshold, s.rag_fetch) == (5, 0.75, 20)


@pytest.mark.parametrize(("env", "match"), [
    ({"RAG_K": "0"}, "RAG_K 0 must be between"),
    ({"RAG_K": "five"}, "not a valid int"),
    ({"RAG_THRESHOLD": "1.5"}, "RAG_THRESHOLD"),
    ({"RAG_K": "10", "RAG_FETCH": "5"}, "at least RAG_K"),
])  # fmt: skip
def test_bad_rag_settings_are_refused(env: dict[str, str], match: str) -> None:
    with pytest.raises(ConfigError, match=match):
        load_settings(env_file=None, environ=env)


def test_unset_flags_take_the_configured_value_and_flags_override(monkeypatch) -> None:
    seen = {}

    def handler(args, settings):
        seen.update(k=args.k, threshold=args.threshold, fetch=args.fetch)
        return 0

    monkeypatch.setattr(cli, "cmd_rag_ask", handler)
    monkeypatch.setenv("RAG_K", "7")
    monkeypatch.setenv("RAG_FETCH", "30")
    assert cli.main(["--env-file", "/nonexistent", "rag", "ask", "q", "--threshold", "0.5"]) == 0
    assert seen == {"k": 7, "threshold": 0.5, "fetch": 30}


# ---- status is dated ------------------------------------------------------------------------


def test_status_facts_say_on_which_date_they_are_true() -> None:
    dated = GraphContext(Resolution("q"), as_of=date(2026, 12, 31))
    assert dated.status("LAPSED") == "status LAPSED as of 2026-12-31 (the data snapshot date)"
    assert "not known" in GraphContext(Resolution("q")).status("LAPSED")


def test_the_snapshot_date_comes_from_the_dataset_profile() -> None:
    import argparse

    repo = Path(__file__).resolve().parents[1]
    args = argparse.Namespace(data_dir=repo / "data")
    assert cli._snapshot(args, load_settings(env_file=None, environ={})) == date(2026, 12, 31)


# ---- a stopped service is one clean line and exit code 3 -----------------------------------


@pytest.mark.parametrize("exc", [
    "neo4j.exceptions:ServiceUnavailable", "neo4j.exceptions:AuthError",
    "insuregraph.rag.embeddings:EmbeddingError", "insuregraph.rag.generate:GenerationError",
])  # fmt: skip
def test_service_outages_end_with_a_message_not_a_traceback(monkeypatch, capsys, exc) -> None:
    import importlib

    module, name = exc.split(":")
    error = getattr(importlib.import_module(module), name)("connection refused")

    def handler(args, settings):
        raise error

    monkeypatch.setattr(cli, "cmd_rag_ask", handler)
    assert cli.main(["--env-file", "/nonexistent", "rag", "ask", "q"]) == cli.EXIT_UNAVAILABLE
    err = capsys.readouterr().err
    assert err.startswith("Service unavailable:") and "Traceback" not in err


def test_other_errors_are_not_hidden(monkeypatch) -> None:
    def handler(args, settings):
        raise KeyError("a bug")

    monkeypatch.setattr(cli, "cmd_rag_ask", handler)
    with pytest.raises(KeyError):
        cli.main(["--env-file", "/nonexistent", "rag", "ask", "q"])
