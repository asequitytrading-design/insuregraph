"""Tests for the document graph load (Milestone 8b), without a database.

A small sample (PW-DIS-OWN v1+v2 for SUPERSEDES, CG for a shared document) is rendered and
parsed; rows, agreement checks, immutability and Cypher are tested offline with fake drivers.
The live checkpoint is ``insuregraph neo4j load-docs`` (twice) and ``neo4j verify-docs``.
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from insuregraph.corpus.render import render_corpus
from insuregraph.corpus.validate import read_catalog
from insuregraph.documents.readers import _cell_text, parse_file
from insuregraph.graph import verify as structured_verify
from insuregraph.graph.documents import (
    DOC_LABELS,
    DOC_RELATIONSHIPS,
    ENDPOINTS,
    build_rows,
    check_agreement,
    check_immutable,
    constraint_cypher,
    load_documents,
    node_cypher,
    rel_cypher,
    verification_queries,
)
from insuregraph.graph.loader import LoadError, LoadRefused, guard_target
from insuregraph.graph.neo4j_check import DatabaseInventory

REPO = Path(__file__).resolve().parents[1]
CORPUS = REPO / "corpus"
PRODUCTS = {"PR_TERM20", "PR_TERM30", "PR_WHOLE", "PR_CI_PLUS", "PR_DIS_OWN", "PR_DIS_ANY"}
SAMPLE = {("PW-DIS-OWN", 1), ("PW-DIS-OWN", 2), ("CG", 1)}

pytestmark = pytest.mark.skipif(
    shutil.which("pandoc") is None or shutil.which("soffice") is None,
    reason="pandoc and LibreOffice needed",
)


@pytest.fixture(scope="module")
def sample(tmp_path_factory):
    entries = [e for e in read_catalog(CORPUS, PRODUCTS, []) if (e.doc_id, e.version) in SAMPLE]
    out = tmp_path_factory.mktemp("rendered")
    manifest = render_corpus(CORPUS, entries, out, ("html", "docx", "pdf"),
                             CORPUS / "render" / "strip-ground-truth.lua")  # fmt: skip
    parses = {
        (e.doc_id, e.version): {
            fmt: parse_file(out / e.doc_id / f"v{e.version}.{fmt}")
            for fmt in ("pdf", "docx", "html")
        }
        for e in entries
    }
    by_key = {(d["doc_id"], d["version"]): d for d in manifest["documents"]}
    renditions = {k: d["outputs"] for k, d in by_key.items()}
    shas = {k: d["source_sha256"] for k, d in by_key.items()}
    return entries, parses, renditions, shas


@pytest.fixture(scope="module")
def rows(sample):
    return build_rows(*sample)


# ---- rows -----------------------------------------------------------------------------------


def test_one_node_per_version_and_clause(rows) -> None:
    assert [r["key"] for r in rows.nodes["DocumentVersion"]] == [
        "CG@1", "PW-DIS-OWN@1", "PW-DIS-OWN@2",
    ]  # fmt: skip
    keys = {r["key"] for r in rows.nodes["Clause"]}
    assert "PW-DIS-OWN@1#PW-DIS-OWN-4.1" in keys and "PW-DIS-OWN@2#PW-DIS-OWN-4.1" in keys
    assert len(rows.nodes["Clause"]) == 17 + 18 + 10
    assert len(rows.nodes["Rendition"]) == 9  # 3 versions x 3 formats


def test_supersedes_marks_exactly_the_changed_clauses(rows) -> None:
    sup = rows.rels["SUPERSEDES"]
    assert len(sup) == 17  # every v1 clause still present in v2; 3.4 is new in v2
    changed = {r["start"].split("#")[1] for r in sup if r["props"]["text_changed"]}
    assert changed == {"PW-DIS-OWN-1.1", "PW-DIS-OWN-2.1", "PW-DIS-OWN-3.2",
                       "PW-DIS-OWN-4.1", "PW-DIS-OWN-4.2"}  # fmt: skip
    assert all(r["end"].startswith("PW-DIS-OWN@1#") for r in sup)


def test_clauses_carry_provenance_and_tables(rows) -> None:
    clause = next(r["props"] for r in rows.nodes["Clause"]
                  if r["key"] == "PW-DIS-OWN@2#PW-DIS-OWN-3.2")  # fmt: skip
    assert (clause["page_start"], clause["page_end"], clause["source_format"]) == (1, 2, "pdf")
    table = next(r["props"] for r in rows.nodes["Table"]
                 if r["key"] == "PW-DIS-OWN@2#PW-DIS-OWN-3.2#t1")  # fmt: skip
    assert json.loads(table["rows_json"])[2] == ["Maximum monthly benefit", "INR 2,50,000"]


def test_shared_document_applies_to_all_its_products(rows) -> None:
    applies = {r["end"] for r in rows.rels["APPLIES_TO"] if r["start"] == "CG@1"}
    assert applies == PRODUCTS


def test_gold_annotations_are_never_loaded(rows) -> None:
    """Gold is the answer key for M12/evaluation; it must not leak into the graph."""
    blob = json.dumps({"nodes": rows.nodes, "rels": rows.rels}, default=str)
    for marker in ("proposed:", "DEFINES", "MENTIONS", "EXCLUDES", "OwnOccupation"):
        assert marker not in blob, marker


# ---- cross-format agreement ------------------------------------------------------------------


def test_formats_agree(sample) -> None:
    _, parses, _, _ = sample
    assert all(check_agreement(group) == [] for group in parses.values())


def test_disagreement_is_reported(sample) -> None:
    _, parses, _, _ = sample
    group = dict(parses[("CG", 1)])
    docx = group["docx"]
    changed = replace(docx, clauses=[replace(docx.clauses[0], text=docx.clauses[0].text + " x")]
                      + docx.clauses[1:], warnings=["odd heading"])  # fmt: skip
    problems = check_agreement({**group, "docx": changed})
    assert any("CG-1.1 differs from pdf" in p for p in problems)
    assert any("parser warning: odd heading" in p for p in problems)
    assert check_agreement({"docx": docx}) == ["no pdf parse"]


def test_pdf_cells_rejoin_wrapped_lines() -> None:
    assert _cell_text("Total and permanent loss of use of two\nlimbs") == (
        "Total and permanent loss of use of two limbs"
    )
    assert _cell_text("Third-\ndegree burns") == "Third-degree burns"
    assert _cell_text(None) == ""


# ---- Cypher safety ---------------------------------------------------------------------------


def test_cypher_uses_constants_and_parameters() -> None:
    queries = [constraint_cypher(label) for label in DOC_LABELS]
    queries += [node_cypher(label) for label in DOC_LABELS]
    queries += [rel_cypher(t) for t in DOC_RELATIONSHIPS] + list(verification_queries().values())
    allowed = set(DOC_LABELS) | set(DOC_RELATIONSHIPS) | {"Product"}
    for q in queries:
        assert "'" not in q and '"' not in q, q
        assert set(re.findall(r"[(\[]\w*:(\w+)", q)) <= allowed, q


def test_verification_queries_are_read_only() -> None:
    write = re.compile(r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP)\b", re.IGNORECASE)
    assert not any(write.search(q) for q in verification_queries().values())


def test_every_relationship_has_endpoints() -> None:
    assert set(ENDPOINTS) == set(DOC_RELATIONSHIPS)


# ---- immutability and loading with fake drivers ------------------------------------------------


class FakeDriver:
    def __init__(self, existing: dict[str, str] | None = None, drop_products: bool = False):
        self.existing, self.drop_products, self.queries = existing or {}, drop_products, []

    def execute_query(self, query: str, **kwargs: Any):
        self.queries.append(query)
        counters = SimpleNamespace(nodes_created=0, relationships_created=0, constraints_added=0)
        if query.startswith("MATCH (v:DocumentVersion)"):
            return [{"key": k, "sha": v} for k, v in self.existing.items()], None, None
        batch = kwargs.get("rows", [])
        n = 0 if (self.drop_products and "(b:Product" in query) else len(batch)
        return [{"n": n}], SimpleNamespace(counters=counters), None


def test_changed_source_for_a_loaded_version_is_refused(rows) -> None:
    driver = FakeDriver(existing={"PW-DIS-OWN@2": "0" * 64})
    with pytest.raises(LoadRefused, match="immutable.*PW-DIS-OWN@2"):
        load_documents(driver, "insuregraph", rows)


def test_first_load_skips_the_immutability_query(rows) -> None:
    driver = FakeDriver()
    check_immutable(driver, "insuregraph", rows, existing_labels={"Customer", "Policy"})
    assert driver.queries == []


def test_load_needs_the_structured_products(rows) -> None:
    with pytest.raises(LoadError, match="APPLIES_TO.*load the structured graph first"):
        load_documents(FakeDriver(drop_products=True), "insuregraph", rows)


def test_load_sends_every_row(rows) -> None:
    stats = load_documents(FakeDriver(), "insuregraph", rows)
    assert stats.rows["Clause"] == 45 and stats.rows["SUPERSEDES"] == 17


# ---- coexistence with the structured graph ------------------------------------------------------


def test_guard_accepts_document_labels() -> None:
    inv = DatabaseInventory("insuregraph", "x", "Neo4j", "enterprise", "2026", "online", 10,
                            {"Customer": 5, "Clause": 5}, {"CONTAINS_CLAUSE": 5})  # fmt: skip
    guard_target(inv)


def test_structured_total_ignores_document_nodes() -> None:
    q = structured_verify.verification_queries()["total_nodes"]
    assert "Clause" not in q and "Customer" in q
