"""The M12 links as RDF, for SHACL validation (Milestone 12d).

The links live in Neo4j for querying; this module writes the same links as a small RDF graph
from the same offline rows the loaders use, so SHACL can check them with standard shapes
(``shacl/insuregraph-link-shapes.ttl``):

    <data/policy/POL00333>  doc:governedBy  <data/document-version/PW-DIS-OWN@1> .
    <data/document-version/PW-DIS-OWN@1>  a doc:DocumentVersion ;
        doc:effectiveFrom "2017-01-01"^^xsd:date ; doc:appliesTo <data/product/…> .
    <data/clause/PW-DIS-OWN@1%23PW-DIS-OWN-2.1>  a doc:Clause ; doc:clauseKey "PW-DIS-OWN@1#…" ;
        doc:defines ig:OwnOccupation ; doc:appliesTo <data/product/PR_DIS_OWN> .

Clause keys contain ``#``, which ends an IRI's path, so it is percent-encoded in the IRI; the
key itself is kept as a literal. Clause → concept links are annotation properties whose values
are classes (ontology 1.2.0), so this graph adds no individuals of the domain classes.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any
from urllib.parse import quote

from rdflib import RDF, XSD, Graph, Literal, Namespace, URIRef

from insuregraph.corpus.validate import CatalogEntry
from insuregraph.graph.concept_links import RELATIONS, ConceptRows
from insuregraph.graph.documents import version_key
from insuregraph.rdf.builder import DATA, individual

DOC = Namespace("https://example.org/insuregraph/ontology/doc#")
IG = Namespace("https://example.org/insuregraph/ontology#")
LINK_PREDICATES = {rel: DOC[rel.lower()] for rel in RELATIONS}


def version_iri(key: str) -> URIRef:
    return DATA[f"document-version/{quote(key, safe='@')}"]


def clause_iri(key: str) -> URIRef:
    return DATA[f"clause/{quote(key, safe='@')}"]


def build_links_graph(
    entries: Iterable[CatalogEntry],
    governing: Iterable[dict[str, Any]],
    concepts: ConceptRows,
) -> Graph:
    g = Graph()
    g.bind("doc", DOC)
    g.bind("ig", IG)
    g.bind("version", DATA["document-version/"])
    g.bind("clause", DATA["clause/"])
    for e in entries:
        v = version_iri(version_key(e.doc_id, e.version))
        g.add((v, RDF.type, DOC.DocumentVersion))
        g.add((v, DOC.effectiveFrom, Literal(e.effective_from, datatype=XSD.date)))
        if e.effective_to is not None:
            g.add((v, DOC.effectiveTo, Literal(e.effective_to, datatype=XSD.date)))
        for product_id in e.products:
            g.add((v, DOC.appliesTo, individual("products", product_id)))
    for row in governing:
        g.add((individual("policies", row["start"]), DOC.governedBy, version_iri(row["end"])))

    def clause(key: str) -> URIRef:
        c = clause_iri(key)
        g.add((c, RDF.type, DOC.Clause))
        g.add((c, DOC.clauseKey, Literal(key)))
        return c

    for rel in RELATIONS:
        for row in concepts.links.get(rel, []):
            g.add((clause(row["start"]), LINK_PREDICATES[rel], URIRef(row["end"])))
    for row in concepts.products:
        g.add((clause(row["start"]), DOC.appliesTo, individual("products", row["end"])))
    return g


def validate_links(data: Graph, links: Graph, tbox: Graph, shapes: Graph):
    """SHACL on data ∪ links ∪ ontology: the shapes need issue dates (data) and class
    declarations (ontology) next to the links. Inference stays off, as in M4."""
    from insuregraph.validation.shacl import validate_graph

    combined = Graph()
    for part in (data, links, tbox):
        combined += part
    return validate_graph(combined, shapes)
