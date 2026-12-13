"""Build an ontology release from a frozen base version plus an additions file.

Same pattern as the dataset correction pass: the previous version is archived unchanged, the
change is a small reviewable file, and the release is *regenerated* from the two, so a test can
prove ``current == base + change`` byte for byte.

Turtle is the edited, canonical form (rdflib sorts subjects, so diffs stay readable). The
RDF/XML ``.owl`` file is derived from it for tools that prefer that format; both must describe
the same graph.
"""

from __future__ import annotations

from pathlib import Path

from rdflib import OWL, BNode, Graph

ARCHIVE = Path("ontology/archive")
CHANGES = Path("ontology/changes")


def build_release(base_ttl: Path, *additions: Path) -> Graph:
    """Union of the base graph and each additions graph. Additions never remove terms.

    One exception: ``owl:versionInfo`` is release metadata, not a term. When an additions file
    declares a version for an ontology, it replaces the base's label, so a release always has
    exactly one version (1.2.0, not "1.1.0" and "1.2.0").
    """
    g = Graph().parse(base_ttl, format="turtle")
    for path in additions:
        added = Graph().parse(path, format="turtle")
        for ontology, _, _ in added.triples((None, OWL.versionInfo, None)):
            g.remove((ontology, OWL.versionInfo, None))
        g += added
    return g


def canonical_turtle(g: Graph) -> str:
    return g.serialize(format="turtle")


def canonical_rdfxml(g: Graph) -> str:
    """RDF/XML with a stable order.

    rdflib's XML serializer emits flat ``<rdf:Description>`` blocks in store order, which
    changes between Python processes. Block order and property order within a block carry no
    meaning in RDF/XML, so both are sorted. Blank nodes get random ids, so they are refused.
    """
    if any(isinstance(term, BNode) for triple in g for term in triple):
        raise ValueError("canonical_rdfxml does not support blank nodes")
    text = g.serialize(format="xml")
    head, sep, rest = text.partition("  <rdf:Description")
    body, tail = rest.rsplit("</rdf:RDF>", 1)
    blocks = []
    for block in (sep + body).split("  </rdf:Description>\n"):
        if not block.strip():
            continue
        opening, *props = block.rstrip("\n").split("\n")
        blocks.append("\n".join([opening, *sorted(props), "  </rdf:Description>"]) + "\n")
    return head + "".join(sorted(blocks)) + "</rdf:RDF>" + tail


def write_release(g: Graph, ttl_path: Path, owl_path: Path) -> None:
    ttl_path.write_text(canonical_turtle(g), encoding="utf-8")
    owl_path.write_text(canonical_rdfxml(g), encoding="utf-8")
