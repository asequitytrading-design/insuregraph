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
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from pyshacl import validate
from rdflib import RDF, BNode, Graph, Namespace, URIRef
from rdflib.namespace import SH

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


def _path(report: Graph, shapes: Graph, path: object) -> str:
    if isinstance(path, BNode):
        for g in (report, shapes):
            inverse = g.value(path, SH.inversePath)
            if inverse is not None:
                return "^" + _compact(inverse)
        return "<complex path>"
    return _compact(path)


def validate_graph(data: Graph, shapes: Graph) -> ShaclReport:
    conforms, report, _text = validate(
        data,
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
                message=str(report.value(r, SH.resultMessage) or ""),
            )
        )
    return ShaclReport(conforms=bool(conforms), results=tuple(sorted(results)))
