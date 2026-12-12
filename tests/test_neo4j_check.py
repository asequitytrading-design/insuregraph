"""Tests for the read-only Neo4j check (Milestone 5a).

No database is needed: a fake driver records every query it receives. A live check against the
learner's local instance is run by hand with ``insuregraph neo4j check``.
"""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from neo4j.exceptions import AuthError, ClientError, ServiceUnavailable

from insuregraph.cli import EXIT_DATA_INVALID, EXIT_OK, EXIT_USAGE, main
from insuregraph.graph import neo4j_check
from insuregraph.graph.neo4j_check import READ_QUERIES, Neo4jCheckError, check_database

WRITE_CLAUSES = re.compile(
    r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|LOAD\s+CSV|FOREACH|ALTER|START|STOP|GRANT"
    r"|DENY|REVOKE)\b",
    re.IGNORECASE,
)


class FakeDriver:
    """Answers the READ_QUERIES with canned rows and records what was asked."""

    def __init__(self, rows: dict[str, list[dict[str, Any]]], fail: Exception | None = None):
        self.rows, self.fail, self.calls, self.closed = rows, fail, [], False

    def verify_connectivity(self) -> None:
        if self.fail:
            raise self.fail

    def get_server_info(self) -> Any:
        return SimpleNamespace(address="localhost:7687", agent="Neo4j/5.26.0")

    def execute_query(self, query: str, **kwargs: Any) -> Any:
        self.calls.append((query, kwargs))
        name = next(k for k, q in READ_QUERIES.items() if q == query)
        result = self.rows.get(name, [])
        if isinstance(result, Exception):
            raise result
        return result, None, None

    def close(self) -> None:
        self.closed = True


def rows(**overrides: Any) -> dict[str, Any]:
    base = {
        "components": [{"name": "Neo4j Kernel", "versions": ["5.26.0"], "edition": "enterprise"}],
        "databases": [
            {"name": "neo4j", "currentStatus": "online", "default": True},
            {"name": "system", "currentStatus": "online", "default": False},
        ],
        "labels": [],
        "relationships": [],
        "nodes": [{"n": 0}],
        "constraints": [],
    }
    return {**base, **overrides}


# ---- safety -------------------------------------------------------------------------------------


def test_every_query_is_read_only() -> None:
    for name, query in READ_QUERIES.items():
        assert not WRITE_CLAUSES.search(query), f"{name} contains a write clause: {query}"


def test_only_listed_queries_are_sent_with_read_routing() -> None:
    from neo4j import RoutingControl

    driver = FakeDriver(rows())
    check_database(driver, "neo4j")
    assert {q for q, _ in driver.calls} <= set(READ_QUERIES.values())
    assert all(kw["routing_"] == RoutingControl.READ for _, kw in driver.calls)
    data_queries = [kw["database_"] for q, kw in driver.calls if "SHOW DATABASES" not in q]
    assert set(data_queries) <= {"neo4j", "system"}


def test_module_contains_no_other_cypher() -> None:
    """Guard against a write sneaking in outside READ_QUERIES."""
    source = Path(neo4j_check.__file__).read_text(encoding="utf-8")
    body = source.split("READ_QUERIES", 1)[1].split("}", 1)[1]  # code after the dict
    assert not re.search(r'"\s*(MATCH|CALL|SHOW|CREATE|MERGE)\b', body)


# ---- results ----------------------------------------------------------------------------------


def test_empty_database() -> None:
    inv = check_database(FakeDriver(rows()), "neo4j")
    assert inv.is_empty and inv.database_status == "online"
    assert (inv.edition, inv.version, inv.server_agent) == ("enterprise", "5.26.0", "Neo4j/5.26.0")


def test_non_empty_database_is_described() -> None:
    inv = check_database(
        FakeDriver(
            rows(
                labels=[{"label": "Customer", "n": 5}, {"label": "Policy", "n": 8}],
                relationships=[{"type": "OWNED_BY", "n": 8}],
                nodes=[{"n": 13}],
                constraints=[
                    {"name": "c1", "type": "UNIQUENESS", "labelsOrTypes": ["Customer"],
                     "properties": ["customer_id"]}
                ],
            )
        ),
        "neo4j",
    )  # fmt: skip
    assert not inv.is_empty and inv.total_nodes == 13
    assert inv.labels == {"Customer": 5, "Policy": 8}
    assert inv.relationship_types == {"OWNED_BY": 8}
    assert inv.constraints == ("c1 (UNIQUENESS on Customer.customer_id)",)


def test_missing_database_is_reported_not_created() -> None:
    driver = FakeDriver(rows())
    with pytest.raises(Neo4jCheckError, match="'insuregraph' does not exist.*never creates"):
        check_database(driver, "insuregraph")
    assert all("CREATE" not in q for q, _ in driver.calls)


def test_listing_databases_without_privilege_is_tolerated() -> None:
    inv = check_database(FakeDriver(rows(databases=ClientError("denied"))), "neo4j")
    assert inv.database_status == "unknown"


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (AuthError("bad"), "Authentication failed"),
        (ServiceUnavailable("down"), "Cannot reach Neo4j"),
    ],
)
def test_connection_failures_are_actionable(error: Exception, message: str) -> None:
    with pytest.raises(Neo4jCheckError, match=message):
        check_database(FakeDriver(rows(), fail=error), "neo4j")


# ---- CLI ---------------------------------------------------------------------------------------


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD", "NEO4J_DATABASE"):
        monkeypatch.delenv(name, raising=False)
    f = tmp_path / ".env"
    f.write_text(
        "NEO4J_URI=bolt://localhost:7687\nNEO4J_USERNAME=neo4j\n"
        "NEO4J_PASSWORD=s3cret-pw\nNEO4J_DATABASE=neo4j\n"
    )
    return f


def _patch_driver(monkeypatch: pytest.MonkeyPatch, driver: FakeDriver) -> None:
    monkeypatch.setattr("insuregraph.cli.open_driver", lambda settings: driver)


def test_cli_check_empty_database(env: Path, monkeypatch, capsys) -> None:
    driver = FakeDriver(rows())
    _patch_driver(monkeypatch, driver)
    assert main(["--env-file", str(env), "--log-level", "DEBUG", "neo4j", "check"]) == EXIT_OK
    out, err = capsys.readouterr()
    assert "Database 'neo4j': status online, 0 nodes" in out and "is empty" in out
    assert "s3cret-pw" not in out + err and driver.closed


def test_cli_check_warns_when_database_not_empty(env: Path, monkeypatch, capsys) -> None:
    _patch_driver(monkeypatch, FakeDriver(rows(labels=[{"label": "Person", "n": 20}],
                                               nodes=[{"n": 20}])))  # fmt: skip
    assert main(["--env-file", str(env), "neo4j", "check"]) == EXIT_OK
    out = capsys.readouterr().out
    assert "Labels: Person=20" in out and "NOT empty. Nothing was changed" in out


def test_cli_check_failure_exits_one(env: Path, monkeypatch, capsys) -> None:
    driver = FakeDriver(rows(), fail=AuthError("bad"))
    _patch_driver(monkeypatch, driver)
    assert main(["--env-file", str(env), "neo4j", "check"]) == EXIT_DATA_INVALID
    assert "Authentication failed" in capsys.readouterr().out and driver.closed


def test_cli_check_without_settings_is_usage_error(tmp_path: Path, monkeypatch) -> None:
    for name in ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD", "NEO4J_DATABASE"):
        monkeypatch.delenv(name, raising=False)
    none = tmp_path / "none.env"
    code = main(["--env-file", str(none), "--log-level", "ERROR", "neo4j", "check"])
    assert code == EXIT_USAGE
