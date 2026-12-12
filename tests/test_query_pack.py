"""Tests for the structured-graph query pack (Milestone 6).

Offline tests check the pack's files, the oracle and the runner (with a fake driver that answers
from the oracle). The live comparison is ``insuregraph neo4j golden``; it also runs here when
``INSUREGRAPH_LIVE_NEO4J=1`` is set (read-only).
"""

from __future__ import annotations

import datetime as dt
import os
from pathlib import Path
from typing import Any

import pytest

from insuregraph.cli import EXIT_DATA_INVALID, EXIT_OK, EXIT_USAGE, main
from insuregraph.ingestion.gate import run_quality_gate
from insuregraph.queries import oracle
from insuregraph.queries.pack import (
    CaseResult,
    PackError,
    load_pack,
    normalise,
    parse_query_file,
    run_pack,
)
from insuregraph.queries.report import render_report

REPO = Path(__file__).resolve().parents[1]
PACK_DIR = REPO / "queries" / "golden"
REPORT = REPO / "reports" / "golden_questions.md"


@pytest.fixture(scope="module")
def dataset():
    gate = run_quality_gate(REPO / "data")
    assert gate.dataset is not None
    return gate.dataset


@pytest.fixture(scope="module")
def pack():
    return load_pack(PACK_DIR)


# ---- the pack files -------------------------------------------------------------------------


def test_pack_covers_every_structured_golden_question(pack) -> None:
    ids = {q.id for q in pack}
    assert {f"GQ-{i:03d}" for i in range(1, 15)} <= ids  # GQ-015 needs documents (M7+)
    assert {"EX-001", "EX-002", "EX-003"} <= ids
    assert ids == set(oracle.ORACLES)


def test_every_query_has_a_non_empty_case(pack, dataset) -> None:
    """An empty answer cannot tell a correct query from a broken one."""
    for q in pack:
        sizes = [len(oracle.ORACLES[q.id](dataset, **p)) for p in q.cases]
        assert max(sizes) > 0, f"{q.id}: every case is empty {q.cases}"


def test_question_case_is_listed_first(pack) -> None:
    by_id = {q.id: q for q in pack}
    assert by_id["GQ-004"].cases == ({"policy_id": "POL00001"}, {"policy_id": "POL00012"})
    assert by_id["EX-003"].cases[0] == {"customer_id": "CUST0023"}


def _write(tmp_path: Path, name: str, text: str) -> Path:
    p = tmp_path / f"{name}.cypher"
    p.write_text(text, encoding="utf-8")
    return p


HEADER = "// id: {id}\n// question: q\n// definition: d\n// params: {{}}\n// concepts: c\n"


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("MATCH (n) SET n.x = 1 RETURN n", "not read-only"),
        ("MERGE (n:Customer {customer_id: $id}) RETURN n", "not read-only"),
        ("MATCH (p:Policy {policy_id: 'POL00001'}) RETURN p", "must be parameters"),
    ],
)
def test_unsafe_queries_are_rejected(tmp_path: Path, body: str, message: str) -> None:
    with pytest.raises(PackError, match=message):
        parse_query_file(_write(tmp_path, "GQ-900", HEADER.format(id="GQ-900") + body))


def test_role_labels_are_not_mistaken_for_ids(tmp_path: Path) -> None:
    q = parse_query_file(
        _write(tmp_path, "GQ-901", HEADER.format(id="GQ-901") + "RETURN 'POLICYHOLDER' AS role")
    )
    assert q.cypher == "RETURN 'POLICYHOLDER' AS role"


def test_header_problems_are_rejected(tmp_path: Path) -> None:
    with pytest.raises(PackError, match="does not match the file name"):
        parse_query_file(_write(tmp_path, "GQ-902", HEADER.format(id="GQ-999") + "RETURN 1"))
    with pytest.raises(PackError, match="header lacks"):
        parse_query_file(_write(tmp_path, "GQ-903", "// id: GQ-903\nRETURN 1"))


def test_multiline_header_values_are_joined(pack) -> None:
    gq13 = next(q for q in pack if q.id == "GQ-013")
    assert "not designated as a beneficiary (IS_PERSON). 16 customers." in gq13.definition


# ---- the oracle ---------------------------------------------------------------------------------


def test_oracle_answers(dataset) -> None:
    assert [r["policy_id"] for r in oracle.gq_001(dataset, "CUST0001")] == ["POL00075", "POL00199"]
    assert oracle.gq_007(dataset, "POL00001") == [
        {"policy_id": "POL00001", "designations": 2, "total_bp": 10000, "totals_100": True}
    ]
    assert len(oracle.gq_009(dataset)) == 122 and len(oracle.gq_010(dataset)) == 106
    assert len(oracle.gq_012(dataset)) == 253 and len(oracle.gq_013(dataset)) == 16
    assert oracle.ex_003(dataset, "CUST0023") == [
        {"customer_id": "CUST0253", "hops": 2},
        {"customer_id": "CUST0199", "hops": 4},
    ]


def test_gq013_definition_matters(dataset) -> None:
    """Holder/insured only would give 74; including beneficiary designations gives 16."""
    roles = {p.policyholder_customer_id for p in dataset.policies}
    roles |= {p.insured_customer_id for p in dataset.policies}
    assert len({c.customer_id for c in dataset.customers} - roles) == 74
    assert len(oracle.gq_013(dataset)) == 16


# ---- runner ------------------------------------------------------------------------------------


class OracleDriver:
    """Answers each pack query from the oracle, optionally corrupting one query's rows."""

    def __init__(self, pack, dataset, corrupt: str | None = None) -> None:
        self.by_cypher = {q.cypher: q.id for q in pack}
        self.dataset, self.corrupt, self.calls = dataset, corrupt, []

    def execute_query(self, query: str, parameters_: dict[str, Any], **kwargs: Any):
        self.calls.append(kwargs)
        qid = self.by_cypher[query]
        rows = oracle.ORACLES[qid](self.dataset, **parameters_)
        if qid == self.corrupt:
            rows = rows[1:]
        return rows, None, None

    def close(self) -> None:
        pass


def test_runner_matches_when_graph_agrees(pack, dataset) -> None:
    from neo4j import RoutingControl

    driver = OracleDriver(pack, dataset)
    results = run_pack(driver, "insuregraph", pack, dataset)
    assert len(results) == sum(len(q.cases) for q in pack) == 21
    assert all(r.ok for r in results)
    assert all(kw["routing_"] == RoutingControl.READ for kw in driver.calls)


def test_runner_detects_a_wrong_answer(pack, dataset) -> None:
    results = run_pack(OracleDriver(pack, dataset, corrupt="GQ-010"), "db", pack, dataset)
    assert [r.query_id for r in results if not r.ok] == ["GQ-010"]


def test_normalise_driver_values() -> None:
    class Neo4jDate:
        def to_native(self) -> dt.date:
            return dt.date(2021, 5, 1)

    assert normalise(Neo4jDate()) == dt.date(2021, 5, 1)
    assert normalise([Neo4jDate(), "x"]) == [dt.date(2021, 5, 1), "x"]
    assert CaseResult("Q", {}, [{"a": 1}], [{"a": 1}]).ok


# ---- report ------------------------------------------------------------------------------------


def test_committed_report_is_current(pack, dataset) -> None:
    assert REPORT.read_text(encoding="utf-8") == render_report(pack, dataset)


# ---- CLI ---------------------------------------------------------------------------------------


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD", "NEO4J_DATABASE"):
        monkeypatch.delenv(name, raising=False)
    f = tmp_path / ".env"
    f.write_text("NEO4J_URI=bolt://localhost:7687\nNEO4J_USERNAME=neo4j\n"
                 "NEO4J_PASSWORD=s3cret-pw\nNEO4J_DATABASE=insuregraph\n")  # fmt: skip
    return f


def _cli(env: Path, *args: str) -> int:
    return main(["--env-file", str(env), "--log-level", "WARNING", "neo4j", "golden",
                 "--data-dir", str(REPO / "data"), *args])  # fmt: skip


def test_cli_golden_pass_and_report(env, tmp_path, monkeypatch, pack, dataset, capsys) -> None:
    monkeypatch.setattr("insuregraph.cli.open_driver", lambda s: OracleDriver(pack, dataset))
    out = tmp_path / "golden.md"
    assert _cli(env, "--report", str(out)) == EXIT_OK
    assert "21/21 cases match" in capsys.readouterr().out
    assert out.read_text(encoding="utf-8") == REPORT.read_text(encoding="utf-8")


def test_cli_golden_failure_writes_no_report(env, tmp_path, monkeypatch, pack, dataset) -> None:
    monkeypatch.setattr(
        "insuregraph.cli.open_driver", lambda s: OracleDriver(pack, dataset, corrupt="GQ-009")
    )
    out = tmp_path / "golden.md"
    assert _cli(env, "--report", str(out)) == EXIT_DATA_INVALID
    assert not out.exists()


def test_cli_golden_only_and_its_limits(env, tmp_path, monkeypatch, pack, dataset, capsys) -> None:
    monkeypatch.setattr("insuregraph.cli.open_driver", lambda s: OracleDriver(pack, dataset))
    assert _cli(env, "--only", "GQ-004", "EX-003") == EXIT_OK
    assert "4/4 cases match" in capsys.readouterr().out
    assert _cli(env, "--only", "GQ-004", "--report", str(tmp_path / "r.md")) == EXIT_USAGE
    assert _cli(env, "--only", "NOPE") == EXIT_USAGE


# ---- live (opt-in) -------------------------------------------------------------------------


@pytest.mark.skipif(
    os.environ.get("INSUREGRAPH_LIVE_NEO4J") != "1", reason="set INSUREGRAPH_LIVE_NEO4J=1"
)
def test_live_pack_matches(pack, dataset) -> None:
    from insuregraph.config import load_settings
    from insuregraph.graph.neo4j_check import open_driver

    settings = load_settings(env_file=REPO / ".env").neo4j.require()
    driver = open_driver(settings)
    try:
        results = run_pack(driver, settings.database, pack, dataset)
    finally:
        driver.close()
    assert [r.query_id for r in results if not r.ok] == []
