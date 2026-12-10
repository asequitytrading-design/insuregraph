"""The source-to-ontology mapping, and checks that keep it honest.

``ontology/mapping/source_to_ontology.csv`` has one row per CSV column (plus one ``*`` row per
table for its class). Each row has a status:

- ``mapped``   — the ontology term exists; M3 will emit it.
- ``gap``      — no suitable term exists; the proposed name must NOT exist yet (no invented IRIs
                 passed off as real ones). Gaps feed the ontology-extension decision.
- ``excluded`` — deliberately not represented in RDF (e.g. data minimisation).

``validate_mapping`` cross-checks the mapping against the live ontology inventory and the data
contract (``profiling.SPECS``), so drift in either direction is caught by tests.
"""

from __future__ import annotations

import csv
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from insuregraph.ontology.inventory import OntologyInventory
from insuregraph.profiling import SPECS

DEFAULT_MAPPING = Path("ontology/mapping/source_to_ontology.csv")
STATUSES = frozenset({"mapped", "gap", "excluded"})
TARGET_KINDS = frozenset(
    {"class", "class_by_value", "datatype_property", "object_property", "annotation", "none"}
)
ANNOTATIONS = frozenset({"rdfs:label", "rdfs:comment"})
COLUMNS = (
    "source_table",
    "source_column",
    "target_kind",
    "ontology_term",
    "status",
    "xsd_datatype",
    "neo4j",
    "notes",
)


@dataclass(frozen=True)
class MappingRow:
    source_table: str
    source_column: str
    target_kind: str
    ontology_term: str
    status: str
    xsd_datatype: str
    neo4j: str
    notes: str

    def value_classes(self) -> dict[str, str]:
        """For class_by_value rows: source value -> class local name."""
        return dict(pair.split("=", 1) for pair in self.ontology_term.split("|"))


def load_mapping(path: Path = DEFAULT_MAPPING) -> tuple[MappingRow, ...]:
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        if tuple(reader.fieldnames or ()) != COLUMNS:
            raise ValueError(f"{path}: header must be {','.join(COLUMNS)}")
        return tuple(MappingRow(**row) for row in reader)


def table_class(rows: tuple[MappingRow, ...], table: str) -> str:
    return next(r.ontology_term for r in rows if r.source_table == table and r.source_column == "*")


def validate_mapping(rows: tuple[MappingRow, ...], inv: OntologyInventory) -> list[str]:
    """Return a list of human-readable problems; empty means the mapping is consistent."""
    problems: list[str] = []
    kinds = inv.term_kinds()
    classes = {inv.local(c.iri): c for c in inv.classes}

    # Coverage: every contract column exactly once, plus one class row per table.
    seen = Counter((r.source_table, r.source_column) for r in rows)
    for (table, column), n in seen.items():
        if n > 1:
            problems.append(f"{table}.{column}: mapped {n} times")
    for table, spec in SPECS.items():
        for column in ("*", *spec.columns):
            if (table, column) not in seen:
                problems.append(f"{table}.{column}: missing from mapping")
    for table, column in seen:
        if table not in SPECS or (column != "*" and column not in SPECS[table].columns):
            problems.append(f"{table}.{column}: not a column in the data contract")

    for r in rows:
        where = f"{r.source_table}.{r.source_column}"
        if r.status not in STATUSES:
            problems.append(f"{where}: unknown status {r.status!r}")
            continue
        if r.target_kind not in TARGET_KINDS:
            problems.append(f"{where}: unknown target_kind {r.target_kind!r}")
            continue

        if r.status == "excluded":
            if r.ontology_term:
                problems.append(f"{where}: excluded rows must not name an ontology term")
            continue

        if r.status == "gap":
            if r.ontology_term in kinds:
                problems.append(
                    f"{where}: :{r.ontology_term} exists in the ontology; status should be mapped"
                )
            continue

        # status == mapped
        if r.target_kind == "annotation":
            if r.ontology_term not in ANNOTATIONS:
                problems.append(f"{where}: annotation must be one of {sorted(ANNOTATIONS)}")
            continue
        if r.target_kind == "class_by_value":
            parent = table_class(rows, r.source_table)
            for value, cls in r.value_classes().items():
                if cls not in classes:
                    problems.append(f"{where}={value}: :{cls} is not a class in the ontology")
                elif inv.namespace + parent not in classes[cls].superclasses:
                    problems.append(f"{where}={value}: :{cls} is not a subclass of :{parent}")
            continue
        actual_kind = kinds.get(r.ontology_term)
        if actual_kind is None:
            problems.append(f"{where}: :{r.ontology_term} does not exist in the ontology")
            continue
        if actual_kind != r.target_kind:
            problems.append(f"{where}: :{r.ontology_term} is a {actual_kind}, not {r.target_kind}")
            continue
        if r.target_kind in ("datatype_property", "object_property"):
            prop = inv.property(r.ontology_term)
            domains = {inv.local(d) for d in prop.domains}
            source_class = table_class(rows, r.source_table)
            # No declared domain => the reasoner infers no type for the subject: safe to share.
            if domains and source_class not in domains:
                problems.append(
                    f"{where}: :{r.ontology_term} has domain {sorted(domains)}, but rows of "
                    f"{r.source_table} are :{source_class} — the reasoner would re-type them"
                )
            if r.target_kind == "datatype_property":
                ranges = {inv.local(x) for x in prop.ranges}
                if r.xsd_datatype not in ranges:
                    problems.append(
                        f"{where}: xsd_datatype {r.xsd_datatype} differs from range "
                        f"{sorted(ranges)}"
                    )
    return problems


def coverage(rows: tuple[MappingRow, ...]) -> dict[str, dict[str, int]]:
    """Per table: count of columns by status (excluding the ``*`` class rows)."""
    result: dict[str, dict[str, int]] = {}
    for table in SPECS:
        counts = Counter(
            r.status for r in rows if r.source_table == table and r.source_column != "*"
        )
        result[table] = {s: counts.get(s, 0) for s in ("mapped", "gap", "excluded")}
    return result
