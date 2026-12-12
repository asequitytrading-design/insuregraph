"""Tests for the Neo4j model, loader and verification (Milestone 5b), without a database.

``InMemoryGraph`` is a tiny fake that understands exactly the Cypher shapes the loader and
verifier emit (it is keyed by query text built from the same constants), so we can prove
idempotency, batching and endpoint checks offline. The live run against the learner's
``insuregraph`` database is the checkpoint: ``insuregraph neo4j load`` twice, then ``verify``.
"""

from __future__ import annotations

import dataclasses
import re
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from insuregraph.graph import loader, model, verify
from insuregraph.graph.loader import (
    LoadError,
    LoadRefused,
    constraint_cypher,
    guard_target,
    load_dataset,
    node_cypher,
    rel_cypher,
)
from insuregraph.graph.model import (
    NODES,
    RELATIONSHIPS,
    GraphModelError,
    expected_counts,
    node_rows,
    to_bp,
    to_minor,
)
from insuregraph.graph.neo4j_check import DatabaseInventory
from insuregraph.graph.verify import verification_queries, verify_graph
from insuregraph.ingestion.gate import run_quality_gate

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def dataset():
    gate = run_quality_gate(REPO / "data")
    assert gate.dataset is not None
    return gate.dataset


# ---- a fake graph that executes the loader's Cypher ------------------------------------------


class InMemoryGraph:
    def __init__(self, drop_endpoint: str | None = None) -> None:
        self.nodes: dict[tuple[str, str], dict[str, Any]] = {}
        self.rels: set[tuple[str, str, str, str, str]] = set()  # (type, sl, sk, el, ek)
        self.constraints: set[str] = set()
        self.queries: list[tuple[str, dict[str, Any]]] = []
        self.drop_endpoint = drop_endpoint  # simulate a missing node key
        self.by_query = {constraint_cypher(s): ("constraint", s) for s in NODES}
        self.by_query |= {node_cypher(s): ("node", s) for s in NODES}
        self.by_query |= {rel_cypher(s): ("rel", s) for s in RELATIONSHIPS}

    def execute_query(self, query: str, **kwargs: Any):
        params = {k: v for k, v in kwargs.items() if not k.endswith("_")}
        self.queries.append((query, kwargs))
        c = SimpleNamespace(constraints_added=0, nodes_created=0, relationships_created=0,
                            properties_set=0)  # fmt: skip
        kind, spec = self.by_query.get(query, (None, None))
        n = 0
        if kind == "constraint":
            if spec.label not in self.constraints:
                self.constraints.add(spec.label)
                c.constraints_added = 1
        elif kind == "node":
            for row in params["rows"]:
                if row["key"] == self.drop_endpoint:
                    continue
                k = (spec.label, row["key"])
                if k not in self.nodes:
                    c.nodes_created += 1
                self.nodes.setdefault(k, {}).update(row["props"])
                c.properties_set += len(row["props"])
                n += 1
        elif kind == "rel":
            for row in params["rows"]:
                a, b = (spec.start.label, row["start"]), (spec.end.label, row["end"])
                if a in self.nodes and b in self.nodes:
                    r = (spec.type, *a, *b)
                    if r not in self.rels:
                        c.relationships_created += 1
                    self.rels.add(r)
                    n += 1
        else:
            raise AssertionError(f"unexpected query: {query}")
        return [{"n": n}], SimpleNamespace(counters=c), ["n"]


def _inv(database="insuregraph", labels=None, rels=None, status="online") -> DatabaseInventory:
    labels, rels = labels or {}, rels or {}
    total = sum(labels.values())
    return DatabaseInventory(
        database, "localhost:7687", "Neo4j", "enterprise", "2026.10", status, total, labels, rels
    )


# ---- model -----------------------------------------------------------------------------------


def test_money_and_percent_are_exact_integers() -> None:
    assert to_minor(Decimal("883594.87")) == 88359487
    assert to_minor(Decimal("0.00")) == 0
    assert to_bp(Decimal("53.69")) + to_bp(Decimal("46.31")) == 10000  # float would give 100.00…01
    with pytest.raises(GraphModelError, match="more than 2 decimal places"):
        to_minor(Decimal("1.005"))


def test_node_properties_are_explicit_and_typed(dataset) -> None:
    cust = node_rows(dataset, model.CUSTOMER)[0]["props"]
    assert "email" not in cust and "phone" not in cust  # data minimisation
    pol = node_rows(dataset, model.POLICY)[0]["props"]
    assert isinstance(pol["face_amount_minor"], int) and "face_amount" not in pol
    assert type(pol["issue_date"]).__name__ == "date"
    assert all(not isinstance(v, (float, Decimal)) for r in node_rows(dataset, model.BENEFICIARY)
               for v in r["props"].values())  # fmt: skip


def test_expected_counts(dataset) -> None:
    nodes, rels = expected_counts(dataset)
    assert nodes == {"Product": 6, "Customer": 350, "Policy": 430, "Claim": 189,
                     "Beneficiary": 558}  # fmt: skip
    assert sum(rels.values()) == 2595 and rels["IS_PERSON"] == 558


# ---- Cypher safety ---------------------------------------------------------------------------


def test_cypher_uses_parameters_for_every_value(dataset) -> None:
    """No business value ever appears inside query text."""
    queries = [constraint_cypher(s) for s in NODES] + [node_cypher(s) for s in NODES]
    queries += [rel_cypher(s) for s in RELATIONSHIPS] + list(verification_queries().values())
    sample_ids = {dataset.customers[0].customer_id, dataset.policies[0].policy_id, "INR"}
    for q in queries:
        assert not any(v in q for v in sample_ids), q
        assert "'" not in q and '"' not in q, f"string literal in Cypher: {q}"


def test_labels_and_types_come_only_from_the_model() -> None:
    allowed = {s.label for s in NODES} | {s.type for s in RELATIONSHIPS}
    for q in [node_cypher(s) for s in NODES] + [rel_cypher(s) for s in RELATIONSHIPS]:
        used = set(re.findall(r"[(\[]\w*:(\w+)", q))
        assert used <= allowed, (q, used - allowed)


def test_verification_queries_are_read_only() -> None:
    write = re.compile(r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP)\b", re.IGNORECASE)
    for name, q in verification_queries().items():
        assert not write.search(q), name
    assert not write.search(verify.SAMPLE_QUERY)


# ---- guard -----------------------------------------------------------------------------------


@pytest.mark.parametrize("db", ["neo4j", "system"])
def test_protected_databases_are_refused(db: str) -> None:
    with pytest.raises(LoadRefused, match="protected"):
        guard_target(_inv(database=db))


def test_foreign_data_is_refused() -> None:
    with pytest.raises(LoadRefused, match="outside the InsureGraph model"):
        guard_target(_inv(labels={"Person": 3}))
    with pytest.raises(LoadRefused, match="outside the InsureGraph model"):
        guard_target(_inv(rels={"KNOWS": 1}))


def test_empty_or_own_data_is_accepted() -> None:
    guard_target(_inv())
    guard_target(_inv(labels={"Customer": 350, "Policy": 430}, rels={"OWNED_BY": 430}))


def test_offline_database_is_refused() -> None:
    with pytest.raises(LoadRefused, match="not online"):
        guard_target(_inv(status="offline"))


# ---- load ------------------------------------------------------------------------------------


def test_load_creates_everything_once_and_is_idempotent(dataset) -> None:
    g = InMemoryGraph()
    first = load_dataset(g, "insuregraph", dataset, batch_size=100)
    assert (first.constraints_added, first.nodes_created, first.relationships_created) == (
        5, 1533, 2595,
    )  # fmt: skip
    second = load_dataset(g, "insuregraph", dataset, batch_size=100)
    assert (second.constraints_added, second.nodes_created, second.relationships_created) == (
        0, 0, 0,
    )  # fmt: skip
    assert len(g.nodes) == 1533 and len(g.rels) == 2595


def test_constraints_come_before_any_data(dataset) -> None:
    g = InMemoryGraph()
    load_dataset(g, "insuregraph", dataset)
    kinds = [g.by_query[q][0] for q, _ in g.queries]
    assert kinds[:5] == ["constraint"] * 5
    assert kinds.index("rel") > max(i for i, k in enumerate(kinds) if k == "node")


def test_batching(dataset) -> None:
    g = InMemoryGraph()
    stats = load_dataset(g, "insuregraph", dataset, batch_size=200)
    sizes = [len(kw["rows"]) for _, kw in g.queries if "rows" in kw]
    assert max(sizes) <= 200 and sum(sizes) == 1533 + 2595
    assert stats.batches == len(sizes)
    assert all(kw["database_"] == "insuregraph" for _, kw in g.queries)


def test_short_node_batch_stops_the_load(dataset) -> None:
    missing = dataset.products[0].product_id
    with pytest.raises(LoadError, match="Product: wrote 5 of 6 rows"):
        load_dataset(InMemoryGraph(drop_endpoint=missing), "insuregraph", dataset)


def test_missing_relationship_endpoint_stops_the_load(dataset) -> None:
    """All nodes load, but policies point at a product that was never loaded."""
    no_product = dataclasses.replace(dataset, products=dataset.products[1:])
    with pytest.raises(LoadError, match="ISSUED_AS: .* found no Policy/Product endpoint"):
        load_dataset(InMemoryGraph(), "insuregraph", no_product)


def test_invalid_batch_size(dataset) -> None:
    with pytest.raises(ValueError, match="batch_size"):
        load_dataset(InMemoryGraph(), "insuregraph", dataset, batch_size=0)


# ---- verification ----------------------------------------------------------------------------


class FakeReader:
    """Answers verification queries with given values (default: the expected ones)."""

    def __init__(self, dataset, overrides: dict[str, int] | None = None, sample=None) -> None:
        self.values = {**verify.expected_values(dataset), **(overrides or {})}
        self.by_query = {q: name for name, q in verification_queries().items()}
        self.sample = sample if sample is not None else [verify.sample_expected(dataset)]

    def execute_query(self, query: str, **kwargs: Any):
        if query == verify.SAMPLE_QUERY:
            return self.sample, None, None
        return [{"n": self.values[self.by_query[query]]}], None, None


def test_expected_values_from_dataset(dataset) -> None:
    exp = verify.expected_values(dataset)
    assert exp["total_nodes"] == 1533 and exp["relationships:COVERS"] == 430
    assert exp["allocation_total:Policy"] == 0
    assert all(exp[f"cardinality:{r.type}"] == 0 for r in RELATIONSHIPS)


def test_verify_passes_on_expected_graph(dataset) -> None:
    report = verify_graph(FakeReader(dataset), "insuregraph", dataset)
    assert report.passed and len(report.checks) == len(verification_queries()) + 1


@pytest.mark.parametrize(
    "override",
    [
        {"nodes:Customer": 355},  # Lab 01 mixed in
        {"duplicate_key:Policy": 1},
        {"cardinality:OWNED_BY": 2},
        {"unlinked:Customer": 99},
        {"allocation_total:Policy": 1},
    ],
)
def test_verify_detects_problems(dataset, override) -> None:
    report = verify_graph(FakeReader(dataset, override), "insuregraph", dataset)
    assert not report.passed and [c.name for c in report.failures] == list(override)


def test_verify_detects_wrong_traversal(dataset) -> None:
    wrong = [{**verify.sample_expected(dataset), "product": "PR_OTHER"}]
    report = verify_graph(FakeReader(dataset, sample=wrong), "insuregraph", dataset)
    assert [c.name.split(":")[0] for c in report.failures] == ["sample_traversal"]


def test_cardinality_direction() -> None:
    by_type = {r.type: verify.cardinality_cypher(r) for r in RELATIONSHIPS}
    assert "(x)-[:OWNED_BY]->(:Customer)" in by_type["OWNED_BY"]  # policy owns the edge
    assert "MATCH (x:Claim)" in by_type["HAS_CLAIM"]  # a claim has exactly one incoming
    assert "(x)<-[:HAS_CLAIM]-(:Policy)" in by_type["HAS_CLAIM"]
    assert "MATCH (x:Beneficiary)" in by_type["IS_PERSON"]


def test_module_constants() -> None:
    assert loader.PROTECTED_DATABASES == {"system", "neo4j"}
