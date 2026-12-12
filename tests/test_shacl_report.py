"""Tests for the SHACL validation reports (Milestone 4c)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from rdflib import Graph

from insuregraph.cli import EXIT_DATA_INVALID, EXIT_OK, main
from insuregraph.ingestion.gate import run_quality_gate
from insuregraph.ontology.inventory import build_inventory, load_ontology
from insuregraph.ontology.mapping import load_mapping
from insuregraph.rdf.builder import BuildInfo, build_graph
from insuregraph.rdf.report import serialize
from insuregraph.validation.shacl import ShaclReport, ShaclResult, load_shapes, validate_graph
from insuregraph.validation.shacl_report import (
    MAX_MD_RESULTS,
    Inputs,
    render_json,
    render_markdown,
    report_to_dict,
    sha256_file,
    sha256_text,
)

REPO = Path(__file__).resolve().parents[1]
SHAPES = REPO / "shacl" / "insuregraph-shapes.ttl"
ENTITIES = REPO / "shacl" / "fixtures" / "entities_invalid.ttl"
COMMITTED_MD = REPO / "reports" / "shacl_validation_report.md"
COMMITTED_JSON = REPO / "reports" / "shacl_validation_report.json"


@pytest.fixture(scope="module")
def shapes() -> Graph:
    return load_shapes(SHAPES)


def _inputs(path: str, data: Graph, data_sha: str) -> Inputs:
    return Inputs(path, len(data), data_sha, "shacl/insuregraph-shapes.ttl", sha256_file(SHAPES))


@pytest.fixture(scope="module")
def entities_doc(shapes: Graph) -> dict:
    data = Graph().parse(ENTITIES)
    report = validate_graph(data, shapes)
    return report_to_dict(report, _inputs("x.ttl", data, sha256_file(ENTITIES)))


# ---- the committed report for the real data ---------------------------------------------------


def test_committed_reports_are_current(shapes: Graph) -> None:
    """Rebuild the data graph in-process; the report must match the committed bytes exactly."""
    tbox = load_ontology(REPO / "ontology" / "insuregraph.owl")
    gate = run_quality_gate(REPO / "data")
    assert gate.dataset is not None
    g = build_graph(
        gate.dataset,
        load_mapping(REPO / "ontology" / "mapping" / "source_to_ontology.csv"),
        build_inventory(tbox),
        BuildInfo("1.1.0", "1.1.0"),
    )
    # Same SHA-256 as reports/rdf_build_summary.md: the two reports describe the same graph.
    doc = report_to_dict(
        validate_graph(g, shapes),
        _inputs("build/rdf/insuregraph-data.ttl", g, sha256_text(serialize(g))),
    )
    assert COMMITTED_JSON.read_text(encoding="utf-8") == render_json(doc)
    assert COMMITTED_MD.read_text(encoding="utf-8") == render_markdown(doc)
    rdf_summary = (REPO / "reports" / "rdf_build_summary.md").read_text(encoding="utf-8")
    assert doc["data"]["sha256"] in rdf_summary


def test_real_data_report_content() -> None:
    doc = json.loads(COMMITTED_JSON.read_text(encoding="utf-8"))
    assert doc["schema_version"] == 1 and doc["conforms"] is True
    assert doc["counts"] == {"Violation": 0, "Warning": 2, "Info": 0}
    assert [r["focus_node"] for r in doc["results"]] == [
        "beneficiary:BEN00490",
        "beneficiary:BEN00510",
    ]


# ---- structure ----------------------------------------------------------------------------------


def test_json_contract(entities_doc: dict) -> None:
    assert set(entities_doc) == {
        "schema_version", "conforms", "data", "shapes", "counts", "by_shape", "by_entity",
        "results",
    }  # fmt: skip
    assert entities_doc["conforms"] is False
    assert entities_doc["counts"] == {"Violation": 17, "Warning": 2, "Info": 0}
    assert set(entities_doc["results"][0]) == {
        "severity", "focus_node", "path", "component", "source_shape", "value", "message",
    }  # fmt: skip


def test_summaries_add_up(entities_doc: dict) -> None:
    n = len(entities_doc["results"])
    assert sum(s["count"] for s in entities_doc["by_shape"]) == n
    assert sum(sum(c.values()) for c in entities_doc["by_entity"].values()) == n
    assert entities_doc["by_entity"]["claim"] == {"Violation": 6, "Warning": 0, "Info": 0}
    severities = [s["severity"] for s in entities_doc["by_shape"]]
    assert severities == sorted(severities, key=["Violation", "Warning", "Info"].index)


def test_markdown_lists_every_result(entities_doc: dict) -> None:
    md = render_markdown(entities_doc)
    assert "DOES NOT CONFORM — 17 violation(s), 2 warning(s)" in md
    for r in entities_doc["results"]:
        assert f"`{r['focus_node']}`" in md


def test_messages_use_compact_iris(entities_doc: dict) -> None:
    messages = " ".join(r["message"] for r in entities_doc["results"])
    assert "https://example.org/insuregraph/data/" not in messages
    assert "Policyholder customer:CUST9106 is 17" in messages


def test_rendering_is_deterministic(entities_doc: dict) -> None:
    assert render_json(entities_doc) == render_json(json.loads(render_json(entities_doc)))
    assert render_markdown(entities_doc) == render_markdown(entities_doc)


def test_markdown_escapes_pipes_and_caps_long_lists() -> None:
    results = tuple(
        ShaclResult("Violation", f"policy:POL{i:05d}", "ig:policyId", "X", "igsh:S", "a|b", "m")
        for i in range(MAX_MD_RESULTS + 5)
    )
    doc = report_to_dict(ShaclReport(False, results), Inputs("d", 0, "h", "s", "h"))
    md = render_markdown(doc)
    assert "a\\|b" in md and "… 5 more in the JSON report." in md
    assert len(doc["results"]) == MAX_MD_RESULTS + 5  # JSON keeps everything


# ---- CLI ----------------------------------------------------------------------------------------


def test_cli_writes_reports_only_when_asked(tmp_path: Path, capsys) -> None:
    env = ["--env-file", str(tmp_path / "none.env"), "--log-level", "WARNING"]
    before = COMMITTED_JSON.read_bytes()
    args = [*env, "rdf", "validate", "--data", str(ENTITIES), "--shapes", str(SHAPES)]
    assert main(args) == EXIT_DATA_INVALID
    assert COMMITTED_JSON.read_bytes() == before  # a fixture run never touches reports/
    out_dir = tmp_path / "out"
    assert main([*args, "--report-dir", str(out_dir)]) == EXIT_DATA_INVALID
    doc = json.loads((out_dir / "shacl_validation_report.json").read_text(encoding="utf-8"))
    assert doc["counts"]["Violation"] == 17
    assert (out_dir / "shacl_validation_report.md").is_file()
    assert "Wrote" in capsys.readouterr().out


def test_cli_report_for_conforming_fixture(tmp_path: Path) -> None:
    env = ["--env-file", str(tmp_path / "none.env"), "--log-level", "WARNING"]
    valid = REPO / "shacl" / "fixtures" / "valid.ttl"
    code = main([*env, "rdf", "validate", "--data", str(valid), "--report-dir", str(tmp_path)])
    assert code == EXIT_OK
    md = (tmp_path / "shacl_validation_report.md").read_text(encoding="utf-8")
    assert "CONFORMS — 0 violation(s), 0 warning(s)" in md and "No results." in md
