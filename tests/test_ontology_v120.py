"""Checks on the proposed ontology 1.2.0 additions (Milestone 12a).

Approved by the learner on 2026-12-13 and released as 1.2.0. These tests keep the review
mechanical: every M11 concept is covered, nothing already defined is
redefined, every parent exists, and the document links do not turn domain classes into
individuals.
"""

from __future__ import annotations

from pathlib import Path

from rdflib import OWL, RDF, RDFS, BNode, Graph, Namespace, URIRef

from insuregraph.evaluation.extraction import load_gold

REPO = Path(__file__).resolve().parents[1]
CURRENT = REPO / "ontology" / "archive" / "v1.1.0" / "insuregraph.owl.ttl"  # the base
PROPOSAL = REPO / "ontology" / "changes" / "v1.2.0-additions.ttl"
IG = Namespace("https://example.org/insuregraph/ontology#")
DOC = Namespace("https://example.org/insuregraph/ontology/doc#")
PROV = Namespace("http://www.w3.org/ns/prov#")


def proposal() -> Graph:
    return Graph().parse(PROPOSAL, format="turtle")


def current() -> Graph:
    return Graph().parse(CURRENT, format="turtle")


def test_every_concept_of_the_m11_vocabulary_is_now_an_ontology_class() -> None:
    vocab = load_gold(REPO / "corpus").vocabulary  # the gold dropped "proposed:" after 1.2.0
    assert len(vocab) == 41
    release = current() + proposal()
    assert sorted(c for c in vocab if (IG[c], RDF.type, OWL.Class) not in release) == []
    added = {c for c in vocab if (IG[c], RDF.type, OWL.Class) in proposal()}
    assert len(added) == 34  # the other 7 were already in 1.1.0


def test_additions_only_no_existing_term_is_redefined() -> None:
    cur, add = current(), proposal()
    existing = {s for s in cur.subjects() if isinstance(s, URIRef)}
    ontology_iri = next(cur.subjects(RDF.type, OWL.Ontology))
    redefined = {s for s in add.subjects() if s in existing and s != ontology_iri}
    assert redefined == set(), sorted(redefined)


def test_every_new_class_has_a_label_a_comment_and_an_existing_parent() -> None:
    add = proposal()
    known = set(current().subjects(RDF.type, OWL.Class)) | set(add.subjects(RDF.type, OWL.Class))
    for cls in add.subjects(RDF.type, OWL.Class):
        if not str(cls).startswith((str(IG), str(DOC))):
            continue  # PROV-O terms are reused, not defined here
        assert add.value(cls, RDFS.label) is not None, cls
        assert add.value(cls, RDFS.comment) is not None, cls
        for parent in add.objects(cls, RDFS.subClassOf):
            assert parent in known or str(parent).startswith(str(PROV)), (cls, parent)


def test_document_terms_live_in_their_own_namespace() -> None:
    add = proposal()
    for term in ("Document", "DocumentVersion", "Section", "Clause", "Table", "Chunk"):
        assert (DOC[term], RDF.type, OWL.Class) in add, term
        assert (IG[term], None, None) not in add, f"{term} must not be a domain term"


def test_concept_links_are_annotation_properties_so_classes_stay_classes() -> None:
    """A clause links to a concept CLASS. As an object property that link would pun the class
    into an individual; annotation properties carry no logical meaning, so nothing is inferred
    about the class. (An OWL-RL closure cannot show the difference without a declared range, so
    the check is structural.)"""
    add = proposal()
    for link in ("defines", "excludes", "mentions"):
        assert set(add.objects(DOC[link], RDF.type)) == {OWL.AnnotationProperty}, link
        assert (DOC[link], RDFS.domain, None) not in add, link
        assert (DOC[link], RDFS.range, None) not in add, link
    object_props = set(add.subjects(RDF.type, OWL.ObjectProperty))
    domain_classes = set(current().subjects(RDF.type, OWL.Class)) | {
        c for c in add.subjects(RDF.type, OWL.Class) if str(c).startswith(str(IG))
    }
    for prop in object_props:  # no object property may point at a domain concept class
        ranges = set(add.objects(prop, RDFS.range))
        assert not (ranges & domain_classes - {IG.InsuranceProduct, IG.Policy}), prop


def test_provenance_reuses_prov_o_without_importing_it() -> None:
    add = proposal()
    assert (DOC.ExtractionRun, RDFS.subClassOf, PROV.Activity) in add
    assert not list(add.objects(None, OWL.imports))  # local-first: no network at reasoning time


def test_no_blank_nodes_so_the_release_serialises_canonically() -> None:
    assert not any(isinstance(t, BNode) for triple in proposal() for t in triple)


def test_the_proposal_declares_version_1_2_0() -> None:
    ontology = next(current().subjects(RDF.type, OWL.Ontology))
    assert str(proposal().value(ontology, OWL.versionInfo)) == "1.2.0"
