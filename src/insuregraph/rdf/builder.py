"""Build the RDF *data* graph (the ABox) from a validated ``Dataset``, driven by the mapping.

Inputs
- ``Dataset``: typed records that already passed the quality gate (dates are ``date``,
  money is ``Decimal``, flags are ``bool``) — nothing is re-parsed from strings here.
- ``source_to_ontology.csv``: the only place that says which column becomes which RDF term.
- The ontology inventory: the mapping is re-validated against it before anything is built.

Output: an ``rdflib.Graph`` holding instance data only. The ontology (TBox) is NOT copied in;
reasoners and SHACL load it alongside when they need it.

Rules
- Individuals get IRIs ``https://example.org/insuregraph/data/<type>/<id>`` (decision D5).
- Only asserted facts are emitted. Roles (Policyholder, Insured) and inverse edges are left to
  the reasoner (D1).
- Literal datatypes must equal the mapping's ``xsd_datatype``; a mismatch is an error, never a
  silent conversion. Strings are plain literals: in RDF 1.1 ``"x"`` *is* ``"x"^^xsd:string``.
- Every record carries ``prov:wasDerivedFrom`` its source file, and the source files point to
  the dataset version (PROV-O), so any triple can be traced back to a CSV row's file.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import Enum

from rdflib import RDF, RDFS, XSD, Graph, Literal, Namespace, URIRef
from rdflib.namespace import DCTERMS, PROV

from insuregraph.ingestion.readers import Dataset
from insuregraph.ontology.inventory import OntologyInventory
from insuregraph.ontology.mapping import MappingRow, table_class, validate_mapping
from insuregraph.profiling import FOREIGN_KEYS, SPECS

DATA = Namespace("https://example.org/insuregraph/data/")

#: CSV table -> IRI path segment for its individuals.
SEGMENTS = {
    "customers": "customer",
    "products": "product",
    "policies": "policy",
    "claims": "claim",
    "beneficiaries": "beneficiary",
}
SAFE_ID = re.compile(r"^[A-Za-z0-9_-]+$")  # IDs go into IRIs verbatim, so keep them IRI-safe
ANNOTATIONS = {"rdfs:label": RDFS.label, "rdfs:comment": RDFS.comment}


class RdfBuildError(ValueError):
    """The mapping, ontology and data disagree; nothing is built."""


@dataclass(frozen=True)
class BuildInfo:
    dataset_version: str
    ontology_version: str


def individual(table: str, record_id: str) -> URIRef:
    if not SAFE_ID.match(record_id):
        raise RdfBuildError(f"{table}: id {record_id!r} is not IRI-safe")
    return DATA[f"{SEGMENTS[table]}/{record_id}"]


def dataset_iri(version: str) -> URIRef:
    return DATA[f"dataset/{version}"]


def source_iri(version: str, table: str) -> URIRef:
    return DATA[f"source/{version}/{table}.csv"]


def to_literal(value: object, xsd: str, where: str) -> Literal:
    """Typed value -> literal of exactly the mapped datatype, or ``RdfBuildError``."""
    if xsd == "xsd:string":
        if isinstance(value, Enum):
            value = value.value
        if not isinstance(value, str):
            raise RdfBuildError(
                f"{where}: expected text for xsd:string, got {type(value).__name__}"
            )
        return Literal(value)
    expected: dict[str, tuple[type, URIRef]] = {
        "xsd:date": (date, XSD.date),
        "xsd:decimal": (Decimal, XSD.decimal),
        "xsd:integer": (int, XSD.integer),
        "xsd:boolean": (bool, XSD.boolean),
    }
    if xsd not in expected:
        raise RdfBuildError(f"{where}: unsupported datatype {xsd}")
    py_type, datatype = expected[xsd]
    # bool is a subclass of int in Python: reject True as an xsd:integer.
    if not isinstance(value, py_type) or (py_type is int and isinstance(value, bool)):
        raise RdfBuildError(f"{where}: expected {py_type.__name__} for {xsd}, got {value!r}")
    return Literal(value, datatype=datatype)


def build_graph(
    dataset: Dataset, rows: tuple[MappingRow, ...], inv: OntologyInventory, info: BuildInfo
) -> Graph:
    problems = validate_mapping(rows, inv)
    if problems:
        raise RdfBuildError("Mapping is inconsistent:\n  " + "\n  ".join(problems))
    gaps = [f"{r.source_table}.{r.source_column}" for r in rows if r.status == "gap"]
    if gaps:
        raise RdfBuildError(f"Unmapped gap columns cannot be built: {gaps}")

    ig = Namespace(inv.namespace)
    g = Graph()
    g.bind("ig", ig)
    g.bind("prov", PROV)
    g.bind("dcterms", DCTERMS)
    for segment in SEGMENTS.values():
        g.bind(segment, DATA[f"{segment}/"])
    g.bind("src", DATA[f"source/{info.dataset_version}/"])

    ds = dataset_iri(info.dataset_version)
    g.add((ds, RDF.type, PROV.Entity))
    g.add((ds, RDFS.label, Literal("InsureGraph synthetic dataset")))
    g.add((ds, DCTERMS.hasVersion, Literal(info.dataset_version)))

    fk_parent = {(child, col): parent for child, col, parent, _ in FOREIGN_KEYS}
    known_ids = {
        table: {r.key for r in getattr(dataset, table)} for table in SEGMENTS
    }  # for link integrity: an edge must point at an individual that exists

    for table in SEGMENTS:
        src = source_iri(info.dataset_version, table)
        g.add((src, RDF.type, PROV.Entity))
        g.add((src, RDFS.label, Literal(f"{table}.csv")))
        g.add((src, DCTERMS.isPartOf, ds))

        table_rows = [r for r in rows if r.source_table == table and r.status == "mapped"]
        cls = ig[table_class(rows, table)]
        pk = SPECS[table].primary_key
        for record in getattr(dataset, table):
            s = individual(table, record.key)
            g.add((s, RDF.type, cls))
            g.add((s, PROV.wasDerivedFrom, src))
            for r in table_rows:
                if r.source_column == "*":
                    continue
                value = getattr(record, r.source_column)
                where = f"{table}.{r.source_column} [{getattr(record, pk)}]"
                if r.target_kind == "class_by_value":
                    key = value.value if isinstance(value, Enum) else str(value)
                    classes = r.value_classes()
                    if key not in classes:
                        raise RdfBuildError(f"{where}: no class mapped for value {key!r}")
                    g.add((s, RDF.type, ig[classes[key]]))
                elif r.target_kind == "annotation":
                    g.add((s, ANNOTATIONS[r.ontology_term], to_literal(value, "xsd:string", where)))
                elif r.target_kind == "datatype_property":
                    g.add((s, ig[r.ontology_term], to_literal(value, r.xsd_datatype, where)))
                elif r.target_kind == "object_property":
                    parent = fk_parent.get((table, r.source_column))
                    if parent is None:
                        raise RdfBuildError(f"{where}: no foreign key declared for this column")
                    if value not in known_ids[parent]:
                        raise RdfBuildError(f"{where}: {value!r} not found in {parent}")
                    g.add((s, ig[r.ontology_term], individual(parent, value)))
                else:
                    raise RdfBuildError(f"{where}: cannot build target_kind {r.target_kind}")
    return g
