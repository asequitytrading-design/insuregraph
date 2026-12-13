"""Tests for the link query pack and its oracle (Milestone 12d)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from insuregraph.queries.link_oracle import LINK_ORACLES, LinkContext, lx_001, lx_002
from insuregraph.queries.pack import load_pack, run_pack

REPO = Path(__file__).resolve().parents[1]
NS = "https://example.org/insuregraph/ontology#"
DD, OWN, ANY, HAZ, SUI = (NS + n for n in ("DisabilityDefinition", "OwnOccupation",
                                           "AnyOccupation", "Hazard", "Suicide"))  # fmt: skip
CTX = LinkContext(
    insured={"P1": "CUST0001", "P2": "CUST0002"},
    governs={"P1": "PW-A@1", "P2": "PW-A@2"},
    links=(
        ("PW-A@1#PW-A-2.1", "DEFINES", OWN),
        ("PW-A@1#PW-A-5.1", "EXCLUDES", SUI),
        ("PW-A@1#PW-A-2.9", "DEFINES", DD),  # the parent class itself
        ("PW-A@2#PW-A-2.1", "DEFINES", ANY),
    ),
    names={
        DD: "DisabilityDefinition",
        OWN: "OwnOccupation",
        ANY: "AnyOccupation",
        HAZ: "Hazard",
        SUI: "Suicide",
    },  # fmt: skip
    parents={OWN: (DD,), ANY: (DD,), SUI: (HAZ,)},
)


def test_the_pack_parses_is_read_only_and_every_query_has_an_oracle() -> None:
    pack = load_pack(REPO / "queries" / "links")  # load_pack refuses write clauses
    assert {q.id for q in pack} == set(LINK_ORACLES) == {"LX-001", "LX-002"}
    assert all(q.cases[0] == {"policy_id": "POL00333"} for q in pack)


def test_lx_001_follows_only_the_governing_version_and_names_the_root() -> None:
    rows = lx_001(CTX, "P1")
    assert {r["version"] for r in rows} == {"PW-A@1"}
    assert {"customer_id": "CUST0001", "version": "PW-A@1", "clause_id": "PW-A-5.1",
            "relation": "EXCLUDES", "concept": "Suicide", "root": "Hazard"} in rows  # fmt: skip
    assert {r["root"] for r in rows if r["concept"] == "DisabilityDefinition"} == {
        "DisabilityDefinition"  # a root is its own root (SUBCLASS_OF*0..)
    }


def test_lx_002_answers_the_definition_in_force_and_skips_the_parent_class() -> None:
    assert lx_002(CTX, "P1") == [
        {"version": "PW-A@1", "clause_id": "PW-A-2.1", "definition": "OwnOccupation"}
    ]
    assert lx_002(CTX, "P2")[0]["definition"] == "AnyOccupation"  # v2, a different answer


def test_run_pack_uses_the_oracles_it_is_given() -> None:
    pack = tuple(q for q in load_pack(REPO / "queries" / "links") if q.id == "LX-002")

    class Driver:
        def execute_query(self, query, parameters_=None, **_):
            return [], SimpleNamespace(), None

    ctx = LinkContext({"POL00333": "C", "POL00199": "C", "POL00036": "C"},
                      {"POL00333": "X@1", "POL00199": "X@1", "POL00036": "X@1"},
                      (), {DD: "DisabilityDefinition"}, {})  # fmt: skip
    results = run_pack(Driver(), "db", pack, ctx, oracles=LINK_ORACLES)
    assert [r.ok for r in results] == [True, True, True]  # empty graph, empty oracle answer
