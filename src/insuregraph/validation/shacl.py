"""Validate an RDF data graph against the SHACL shapes graph and parse the report.

pySHACL returns a *validation report graph* (itself RDF, ``sh:ValidationReport``). This module
turns each ``sh:ValidationResult`` into a small immutable ``ShaclResult`` so tests and reports
can assert focus node, path, constraint component and severity without string matching.

Choices
- ``inference="none"``: validate what the data graph asserts. (With ``"rdfs"``/``"owlrl"``, the
  ontology's domain/range axioms would add types first, and a misused property could *create*
  the very type a shape then accepts.)
- ``allow_warnings=True``: ``sh:Warning`` results are reported but do not make the graph
  non-conforming; only ``sh:Violation`` does. pySHACL's default would fail on warnings too.
- SPARQL-based constraints: pySHACL passes the query *text* to rdflib once per focus node, and
  rdflib parses it every time (~15 s for our 5 SPARQL rules × ~1,600 focus nodes). The data
  graph is wrapped in ``PreparedQueryGraph``, which parses each distinct query text once and
  reuses it (~1 s). Results are identical (tested).
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from pyshacl import validate
from rdflib import RDF, BNode, Graph, Namespace, URIRef
from rdflib.namespace import SH
from rdflib.plugins.sparql import prepareQuery
from rdflib.plugins.sparql.sparql import Query

DEFAULT_SHAPES = Path("shacl/insuregraph-shapes.ttl")
IGSH = Namespace("https://example.org/insuregraph/shapes#")
PREFIXES = {
    "ig": "https://example.org/insuregraph/ontology#",
    "igsh": str(IGSH),
    "customer": "https://example.org/insuregraph/data/customer/",
    "product": "https://example.org/insuregraph/data/product/",
    "policy": "https://example.org/insuregraph/data/policy/",
    "claim": "https://example.org/insuregraph/data/claim/",
    "beneficiary": "https://example.org/insuregraph/data/beneficiary/",
}


@dataclass(frozen=True, order=True)
class ShaclResult:
    severity: str  # "Violation" | "Warning" | "Info"
    focus_node: str  # compact form, e.g. "policy:POL00001"
    path: str  # "ig:issueDate", or "^ig:beneficiaryOf" for an inverse path
    component: str  # e.g. "MinCountConstraintComponent"
    source_shape: str
    value: str  # offending value, "" when there is none (e.g. a missing property)
    message: str


@dataclass(frozen=True)
class ShaclReport:
    conforms: bool
    results: tuple[ShaclResult, ...]

    @property
    def violations(self) -> tuple[ShaclResult, ...]:
        return tuple(r for r in self.results if r.severity == "Violation")

    @property
    def warnings(self) -> tuple[ShaclResult, ...]:
        return tuple(r for r in self.results if r.severity == "Warning")


@lru_cache(maxsize=256)
def _prepared(text: str) -> Query:
    return prepareQuery(text)


class PreparedQueryGraph(Graph):
    """A Graph whose ``query()`` parses each distinct SPARQL text once and then reuses it."""

    def query(self, query_object: Any, *args: Any, **kwargs: Any):  # type: ignore[override]
        if isinstance(query_object, str):
            query_object = _prepared(query_object)
        return super().query(query_object, *args, **kwargs)


def load_shapes(path: Path = DEFAULT_SHAPES) -> Graph:
    if not path.is_file():
        raise FileNotFoundError(f"SHACL shapes not found at {path}")
    return Graph().parse(path, format="turtle")


def _compact(term: object) -> str:
    if term is None:
        return ""
    text = str(term)
    for prefix, ns in PREFIXES.items():
        if isinstance(term, URIRef) and text.startswith(ns):
            return f"{prefix}:{text[len(ns) :]}"
    return text


def _compact_text(text: str) -> str:
    """Shorten IRIs that SPARQL messages substitute in full ({?value}) to prefix:local form."""
    for prefix, ns in PREFIXES.items():
        text = text.replace(ns, f"{prefix}:")
    return text


def _path(report: Graph, shapes: Graph, path: object) -> str:
    if isinstance(path, BNode):
        for g in (report, shapes):
            inverse = g.value(path, SH.inversePath)
            if inverse is not None:
                return "^" + _compact(inverse)
        return "<complex path>"
    return _compact(path)


def validate_graph(data: Graph, shapes: Graph, *, prepare_queries: bool = True) -> ShaclReport:
    # Same store, no copy: only the query() method differs.
    target = (
        PreparedQueryGraph(store=data.store, identifier=data.identifier)
        if prepare_queries
        else data
    )
    conforms, report, _text = validate(
        target,
        shacl_graph=shapes,
        inference="none",
        allow_warnings=True,
        abort_on_first=False,
    )
    if not isinstance(report, Graph):  # pySHACL returns a ValidationFailure on a broken setup
        raise RuntimeError(f"SHACL validation could not run: {report}")
    results = []
    for r in report.subjects(RDF.type, SH.ValidationResult):
        results.append(
            ShaclResult(
                severity=_compact(report.value(r, SH.resultSeverity)).rsplit("#", 1)[-1],
                focus_node=_compact(report.value(r, SH.focusNode)),
                path=_path(report, shapes, report.value(r, SH.resultPath)),
                component=str(report.value(r, SH.sourceConstraintComponent)).rsplit("#", 1)[-1],
                source_shape=_compact(report.value(r, SH.sourceShape)),
                value=_compact(report.value(r, SH.value)),
                message=_compact_text(str(report.value(r, SH.resultMessage) or "")),
            )
        )
    return ShaclReport(conforms=bool(conforms), results=tuple(sorted(results)))
