"""Tests for GOVERNED_BY: each policy → the wording version in force at its issue date (M12b)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from insuregraph.corpus.validate import CatalogEntry, read_catalog
from insuregraph.domain.models import Policy, Product
from insuregraph.graph.loader import LoadError, guard_target
from insuregraph.graph.neo4j_check import DatabaseInventory
from insuregraph.graph.policy_links import (
    DERIVATION,
    GovernanceError,
    PolicyFacts,
    governing_rows,
    link_policies,
    rows_by_version,
    verification_queries,
)
from insuregraph.ingestion.readers import read_records

REPO = Path(__file__).resolve().parents[1]
RAW = REPO / "data" / "raw"
GOLD = {  # the version-aware golden cases (M7d, ADR-0002)
    "POL00333": "PW-DIS-OWN@1", "POL00199": "PW-DIS-OWN@2", "POL00255": "PW-DIS-OWN@1",
    "POL00036": "PW-DIS-ANY@1", "POL00242": "PW-CI-PLUS@2",
}  # fmt: skip


@pytest.fixture(scope="module")
def catalog() -> list[CatalogEntry]:
    products = {p.product_id for p in read_records(RAW / "products.csv", Product)}
    problems: list[str] = []
    entries = read_catalog(REPO / "corpus", products, problems)
    assert problems == []
    return entries


@pytest.fixture(scope="module")
def policies() -> list[PolicyFacts]:
    return [PolicyFacts(p.policy_id, p.product_id, p.issue_date)
            for p in read_records(RAW / "policies.csv", Policy)]  # fmt: skip


def entry(doc_id, version, products, start, end=None, doc_type="policy_wording") -> CatalogEntry:
    return CatalogEntry(doc_id, version, doc_type, doc_id, tuple(products), start, end, "x.md")


V1 = entry("PW-X", 1, ["PR_X"], date(2017, 1, 1), date(2021, 12, 31))
V2 = entry("PW-X", 2, ["PR_X"], date(2022, 1, 1))


# ---- derivation (offline) ----------------------------------------------------------------------


def test_every_policy_gets_exactly_one_wording(catalog, policies) -> None:
    rows = governing_rows(catalog, policies)
    assert len(rows) == len(policies) == 430
    assert len({r["start"] for r in rows}) == 430


def test_the_golden_policies_land_on_their_gold_versions(catalog, policies) -> None:
    got = {r["start"]: r["end"] for r in governing_rows(catalog, policies)}
    assert {p: got[p] for p in GOLD} == GOLD


def test_the_version_boundary_is_inclusive_on_both_sides() -> None:
    rows = governing_rows([V1, V2], [PolicyFacts("A", "PR_X", date(2021, 12, 31)),
                                     PolicyFacts("B", "PR_X", date(2022, 1, 1))])  # fmt: skip
    assert {r["start"]: r["end"] for r in rows} == {"A": "PW-X@1", "B": "PW-X@2"}


def test_only_policy_wordings_govern_not_brochures_or_shared_documents() -> None:
    brochure = entry("BR-X", 1, ["PR_X"], date(2017, 1, 1), doc_type="brochure")
    shared = entry("DD", 1, ["PR_X"], date(2017, 1, 1), doc_type="disability_definitions")
    rows = governing_rows([brochure, shared, V1, V2], [PolicyFacts("A", "PR_X", date(2019, 5, 1))])
    assert [r["end"] for r in rows] == ["PW-X@1"]


def test_each_edge_records_how_it_was_derived() -> None:
    (row,) = governing_rows([V1, V2], [PolicyFacts("A", "PR_X", date(2019, 5, 1))])
    assert row["props"] == DERIVATION == {
        "derived_from": "catalog", "rule": "issue_date within effective_from..effective_to",
    }  # fmt: skip


@pytest.mark.parametrize(("entries", "why"), [
    ([V2], "no wording"),  # 2019 falls in a gap
    ([V1, V2, entry("PW-Y", 1, ["PR_X"], date(2017, 1, 1))], "2 wordings"),  # overlap
])  # fmt: skip
def test_a_coverage_gap_or_overlap_refuses_the_link(entries, why) -> None:
    with pytest.raises(GovernanceError, match=f"A .*{why}"):
        governing_rows(entries, [PolicyFacts("A", "PR_X", date(2019, 5, 1))])


def test_the_distribution_per_version(catalog, policies) -> None:
    per = rows_by_version(governing_rows(catalog, policies))
    assert sum(per.values()) == 430
    assert set(per) == {"PW-DIS-OWN@1", "PW-DIS-OWN@2", "PW-DIS-ANY@1", "PW-CI-PLUS@1",
                        "PW-CI-PLUS@2", "PW-TERM20@1", "PW-TERM30@1", "PW-WHOLE@1"}  # fmt: skip
    assert per["PW-DIS-OWN@1"] == 29 and per["PW-DIS-OWN@2"] == 37  # ADR-0002's split


# ---- loading (fake driver) ---------------------------------------------------------------------


class FakeDriver:
    def __init__(self, missing: int = 0) -> None:
        self.queries: list[str] = []
        self.missing = missing

    def execute_query(self, query: str, **kwargs: Any):
        self.queries.append(query)
        rows = kwargs.get("rows", [])
        n = len(rows) - self.missing if "MERGE" in query else 0
        counters = SimpleNamespace(relationships_created=n if "MERGE" in query else 0,
                                   relationships_deleted=1 if "DELETE" in query else 0)  # fmt: skip
        return [{"n": n}], SimpleNamespace(counters=counters), None


def test_link_removes_stale_edges_first_then_merges() -> None:
    rows = governing_rows([V1, V2], [PolicyFacts("A", "PR_X", date(2019, 5, 1))])
    driver = FakeDriver()
    stats = link_policies(driver, "insuregraph", rows)
    assert "DELETE" in driver.queries[0] and "MERGE" in driver.queries[1]
    assert (stats.created, stats.removed, stats.rows) == (1, 1, 1)


def test_a_missing_endpoint_stops_the_load_with_a_hint() -> None:
    rows = governing_rows([V1, V2], [PolicyFacts("A", "PR_X", date(2019, 5, 1))])
    with pytest.raises(LoadError, match="load-docs"):
        link_policies(FakeDriver(missing=1), "insuregraph", rows)


def test_verification_covers_counts_dates_agreement_and_gold() -> None:
    q = verification_queries()
    for name in ("relationships:GOVERNED_BY", "policies_without_wording",
                 "policies_with_several_wordings", "outside_effective_dates",
                 "not_a_policy_wording", "disagrees_with_in_force_query"):  # fmt: skip
        assert name in q, name


def test_the_guard_accepts_governed_by_edges() -> None:
    inv = DatabaseInventory(
        database="insuregraph",
        server_address="",
        server_agent="",
        edition="",
        version="",
        database_status="online",
        total_nodes=2,
        labels={"Policy": 1, "DocumentVersion": 1},
        relationship_types={"ISSUED_AS": 1, "APPLIES_TO": 1, "GOVERNED_BY": 1},
    )
    guard_target(inv)  # does not raise
