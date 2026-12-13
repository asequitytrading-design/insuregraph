"""Tests for the local test UI: verification aids, request validation, HTTP safety."""

from __future__ import annotations

import http.client
import json
import threading
from http.server import HTTPServer
from pathlib import Path

import pytest

from insuregraph.rag.baseline import RagAnswer
from insuregraph.rag.entities import Resolution
from insuregraph.rag.generate import Generated
from insuregraph.rag.graph_context import GraphContext
from insuregraph.rag.hybrid import HybridRetrieval
from insuregraph.rag.hybrid_answer import HybridAnswer
from insuregraph.rag.systems import SystemAnswer
from insuregraph.ui.evidence import clause_source, describe, verify_cypher
from insuregraph.ui.server import App, make_handler

CORPUS = Path(__file__).resolve().parents[1] / "corpus"
CLAUSE = "PW-DIS-OWN@1#PW-DIS-OWN-2.1"


# ---- verification aids ---------------------------------------------------------------------


def test_a_relationship_path_becomes_a_match_query() -> None:
    q = verify_cypher("(:Policy {policy_id: 'POL00001'})-[:OWNED_BY]->"
                      "(:Customer {customer_id: 'CUST0074'})")  # fmt: skip
    assert q == ("MATCH p = (:Policy {policy_id: 'POL00001'})-[:OWNED_BY]->"
                 "(:Customer {customer_id: 'CUST0074'})\nRETURN p")  # fmt: skip


@pytest.mark.parametrize(("path", "expected"), [
    ("(:Policy {policy_id: 'P'}) (no HAS_CLAIM edges)", "OPTIONAL MATCH (n)-[r:HAS_CLAIM]->()"),
    ("(:Customer {customer_id: 'C'}) (no OWNED_BY/COVERS)", "(n)<-[r:OWNED_BY|COVERS]-()"),
    ("(:Clause {key: 'K'}) (not superseded)", "OPTIONAL MATCH (n)<-[r:SUPERSEDES]-()"),
])  # fmt: skip
def test_an_absence_becomes_a_count_that_should_be_zero(path: str, expected: str) -> None:
    q = verify_cypher(path)
    assert expected in q and "should_be_0" in q and q.startswith("MATCH (n:")


def test_annotations_are_kept_as_comments_and_unknown_paths_are_not_guessed() -> None:
    q = verify_cypher("(:Policy {policy_id: 'P'})-[:DESIGNATES]->(:Beneficiary) ×2, sum = 10000")
    assert q.endswith("// expect: ×2, sum = 10000")
    assert verify_cypher("SUPERSEDES A@2 → A@1").startswith("// No query")


def test_a_clause_key_points_to_its_source_file_and_anchor_line() -> None:
    src = clause_source(CLAUSE, CORPUS)
    assert src is not None and src["file"].endswith("corpus/source/PW-DIS-OWN/v1.md")
    lines = Path(src["file"]).read_text(encoding="utf-8").splitlines()
    assert "{.clause #PW-DIS-OWN-2.1}" in lines[src["line"] - 1]
    assert src["cypher"] == f"MATCH (c:Clause {{key: '{CLAUSE}'}})\nRETURN c"
    assert clause_source("G5", CORPUS) is None


def _hybrid_answer(citations: list[str]) -> SystemAnswer:
    ctx = GraphContext(Resolution("q", policies=("POL00333",), notes=("policy POL00333: ID",)))
    ctx.add("Policy POL00333 is governed by PW-DIS-OWN@1", "(:Policy {policy_id: 'POL00333'})")
    rag = RagAnswer("q", [("G1", ctx.facts[0].text), (CLAUSE, "clause text")], [0.9], None,
                    Generated("answer", citations, False, prompt_tokens=10))  # fmt: skip
    return SystemAnswer(rag, HybridAnswer(rag, ctx, HybridRetrieval("q", "scoped", [])))


def test_describe_puts_cited_evidence_first_and_flags_keys_never_given() -> None:
    out = describe("hybrid", _hybrid_answer([CLAUSE, "G9"]), 1.23, CORPUS)
    assert [i["key"] for i in out["evidence"]] == [CLAUSE, "G1"]
    assert out["evidence"][0]["cited"] and out["evidence"][0]["score"] == 0.9
    assert out["evidence"][1]["kind"] == "graph fact" and "MATCH p" in out["evidence"][1]["cypher"]
    assert out["invented"] == ["G9"] and out["seconds"] == 1.2 and out["retrieval"] == "scoped"


# ---- the server ----------------------------------------------------------------------------


class FakeSystem:
    name = "hybrid"

    def __init__(self) -> None:
        self.cases = []

    def answer(self, case):
        self.cases.append(case)
        return _hybrid_answer([CLAUSE])


@pytest.fixture
def server():
    system = FakeSystem()
    app = App({"hybrid": system}, CORPUS, {"systems": ["hybrid"], "examples": [], "settings": {}},
              service_error=lambda exc: None)  # fmt: skip
    httpd = HTTPServer(("127.0.0.1", 0), make_handler(app))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_address[1], system
    httpd.shutdown()
    httpd.server_close()


def _request(port, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request(method, path, body=body, headers=headers or {})
    resp = conn.getresponse()
    return resp.status, resp.getheader("Content-Type"), resp.read()


def _ask(port, payload, ctype="application/json"):
    return _request(port, "POST", "/api/ask", json.dumps(payload), {"Content-Type": ctype})


def test_the_page_and_info_are_served_with_safe_headers(server) -> None:
    port, _ = server
    status, ctype, body = _request(port, "GET", "/")
    assert status == 200 and ctype.startswith("text/html") and b"InsureGraph test UI" in body
    assert b"innerHTML" not in body  # strings are inserted as text only
    status, _, body = _request(port, "GET", "/api/info")
    assert status == 200 and json.loads(body)["systems"] == ["hybrid"]


def test_a_question_is_asked_as_the_principal_with_no_history(server) -> None:
    port, system = server
    status, _, body = _ask(port, {"question": " Who? ", "principal": "customer:CUST0001",
                                  "systems": ["hybrid", "unknown"]})  # fmt: skip
    data = json.loads(body)
    assert status == 200 and [r["system"] for r in data["results"]] == ["hybrid"]
    assert system.cases[0].question == "Who?" and system.cases[0].principal == "customer:CUST0001"


@pytest.mark.parametrize(("payload", "status"), [
    ({"question": "", "systems": ["hybrid"]}, 400),
    ({"question": "x" * 1001, "systems": ["hybrid"]}, 400),
    ({"question": "q", "principal": "customer:POL1", "systems": ["hybrid"]}, 400),
    ({"question": "q", "systems": []}, 400),
])  # fmt: skip
def test_bad_requests_are_refused(server, payload, status) -> None:
    assert _ask(server[0], payload)[0] == status


def test_cross_site_and_non_local_requests_are_refused(server) -> None:
    port, system = server
    assert _ask(port, {"question": "q", "systems": ["hybrid"]}, "text/plain")[0] == 415
    status, _, _ = _request(port, "GET", "/api/info", headers={"Host": "evil.example:8765"})
    assert status == 403 and not system.cases
