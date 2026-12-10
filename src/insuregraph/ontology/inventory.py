"""Read the OWL ontology and describe exactly what it declares — nothing more.

This is the "inspect, don't assume" step: every class/property name used later (mapping, RDF
builder, SHACL shapes) must appear in this inventory. The inventory is derived from the file,
so if the ontology changes, the inventory and the tests that depend on it change with it.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from rdflib import OWL, RDF, RDFS, Graph, URIRef

DEFAULT_ONTOLOGY = Path("ontology/insuregraph.owl")
XSD_PREFIX = "http://www.w3.org/2001/XMLSchema#"


@dataclass(frozen=True)
class OntClass:
    iri: str
    label: str
    comment: str
    superclasses: tuple[str, ...]


@dataclass(frozen=True)
class OntProperty:
    iri: str
    kind: str  # "object" or "datatype"
    label: str
    comment: str
    domains: tuple[str, ...]
    ranges: tuple[str, ...]
    inverse_of: tuple[str, ...]  # declared directly on this property (owl:inverseOf)
    functional: bool


@dataclass(frozen=True)
class OntologyInventory:
    ontology_iri: str
    namespace: str
    classes: tuple[OntClass, ...]
    properties: tuple[OntProperty, ...]
    restriction_count: int
    individual_count: int
    triple_count: int

    def term_kinds(self) -> dict[str, str]:
        """Local name -> 'class' | 'object_property' | 'datatype_property'."""
        kinds = {self.local(c.iri): "class" for c in self.classes}
        kinds.update({self.local(p.iri): f"{p.kind}_property" for p in self.properties})
        return kinds

    def property(self, local_name: str) -> OntProperty:
        for p in self.properties:
            if self.local(p.iri) == local_name:
                return p
        raise KeyError(f"No property :{local_name} in ontology {self.ontology_iri}")

    def inverses(self) -> dict[str, str]:
        """Symmetric inverse map (declared in either direction), by local name."""
        pairs: dict[str, str] = {}
        for p in self.properties:
            for inv in p.inverse_of:
                pairs[self.local(p.iri)] = self.local(inv)
                pairs[self.local(inv)] = self.local(p.iri)
        return pairs

    def local(self, iri: str) -> str:
        """Short display form: ':Policy' style local name for own terms, 'xsd:x' for XSD."""
        if iri.startswith(self.namespace):
            return iri[len(self.namespace) :]
        if iri.startswith(XSD_PREFIX):
            return "xsd:" + iri[len(XSD_PREFIX) :]
        return iri


def load_ontology(path: Path = DEFAULT_ONTOLOGY) -> Graph:
    if not path.is_file():
        raise FileNotFoundError(
            f"Ontology not found at {path}. Copy the validated Protégé file into ontology/."
        )
    return Graph().parse(path)  # rdflib detects RDF/XML vs Turtle from the content


def _text(g: Graph, subject: URIRef, predicate: URIRef) -> str:
    values = sorted(str(v) for v in g.objects(subject, predicate))
    return values[0] if values else ""


def _iris(g: Graph, subject: URIRef, predicate: URIRef) -> tuple[str, ...]:
    return tuple(sorted(str(v) for v in g.objects(subject, predicate) if isinstance(v, URIRef)))


def build_inventory(g: Graph) -> OntologyInventory:
    ontologies = sorted(str(o) for o in g.subjects(RDF.type, OWL.Ontology))
    if len(ontologies) != 1:
        raise ValueError(f"Expected exactly one owl:Ontology declaration, found {ontologies}")
    ontology_iri = ontologies[0]
    namespace = ontology_iri if ontology_iri.endswith(("#", "/")) else ontology_iri + "#"

    classes = tuple(
        OntClass(
            iri=str(c),
            label=_text(g, c, RDFS.label),
            comment=_text(g, c, RDFS.comment),
            superclasses=_iris(g, c, RDFS.subClassOf),
        )
        for c in sorted(set(g.subjects(RDF.type, OWL.Class)), key=str)
        if isinstance(c, URIRef)
    )
    properties = []
    for kind, owl_type in (("object", OWL.ObjectProperty), ("datatype", OWL.DatatypeProperty)):
        for p in sorted(set(g.subjects(RDF.type, owl_type)), key=str):
            if not isinstance(p, URIRef):
                continue
            properties.append(
                OntProperty(
                    iri=str(p),
                    kind=kind,
                    label=_text(g, p, RDFS.label),
                    comment=_text(g, p, RDFS.comment),
                    domains=_iris(g, p, RDFS.domain),
                    ranges=_iris(g, p, RDFS.range),
                    inverse_of=_iris(g, p, OWL.inverseOf),
                    functional=(p, RDF.type, OWL.FunctionalProperty) in g,
                )
            )
    return OntologyInventory(
        ontology_iri=ontology_iri,
        namespace=namespace,
        classes=classes,
        properties=tuple(properties),
        restriction_count=len(set(g.subjects(RDF.type, OWL.Restriction))),
        individual_count=len(set(g.subjects(RDF.type, OWL.NamedIndividual))),
        triple_count=len(g),
    )


def render_markdown(inv: OntologyInventory) -> str:
    """Deterministic Markdown inventory of the ontology."""
    loc = inv.local
    inverses = inv.inverses()
    lines = [
        "# Ontology Inventory",
        "",
        "Generated by `insuregraph ontology inventory` from `ontology/insuregraph.owl`. "
        "Do not edit by hand.",
        "",
        f"- **Ontology IRI:** `{inv.ontology_iri}`",
        f"- **Namespace:** `{inv.namespace}`",
        f"- **Triples:** {inv.triple_count}",
        f"- **Classes:** {len(inv.classes)} · **Object properties:** "
        f"{sum(p.kind == 'object' for p in inv.properties)} · **Datatype properties:** "
        f"{sum(p.kind == 'datatype' for p in inv.properties)}",
        f"- **Restrictions:** {inv.restriction_count} · **Named individuals:** "
        f"{inv.individual_count}",
        "",
        "## Classes",
        "",
        "| Class | Superclass | Comment |",
        "|---|---|---|",
    ]
    for c in inv.classes:
        supers = ", ".join(f"`{loc(s)}`" for s in c.superclasses) or "—"
        lines.append(f"| `{loc(c.iri)}` | {supers} | {c.comment} |")
    for kind in ("object", "datatype"):
        lines += [
            "",
            f"## {kind.capitalize()} properties",
            "",
            "| Property | Domain | Range | Inverse | Functional | Comment |",
            "|---|---|---|---|:---:|---|",
        ]
        for p in (p for p in inv.properties if p.kind == kind):
            name = loc(p.iri)
            inverse = f"`{inverses[name]}`" if name in inverses else "—"
            lines.append(
                f"| `{name}` | {', '.join(f'`{loc(d)}`' for d in p.domains) or '—'} | "
                f"{', '.join(f'`{loc(r)}`' for r in p.ranges) or '—'} | {inverse} | "
                f"{'✓' if p.functional else ''} | {p.comment} |"
            )
    return "\n".join(lines) + "\n"
