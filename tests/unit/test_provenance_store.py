from rdflib import RDF, Literal, URIRef

from semquill.domain.annotation import Target
from semquill.provenance.store import ProvenanceStore, ResourceProvenance, TripleProvenance

LORCA = URIRef("https://example.org/id/lorca")
PERSON = URIRef("https://schema.org/Person")
TYPE_TRIPLE = (LORCA, RDF.type, PERSON)
NAME_TRIPLE = (LORCA, URIRef("https://schema.org/name"), Literal("Lorca"))


def test_resource_provenance_queryable_without_triples():
    store = ProvenanceStore()
    rec = ResourceProvenance(LORCA, "person", "ann-1", "ann-1", Target("b1", 0, 5))
    store.add_resource(rec)
    assert store.for_resource(LORCA) == (rec,)
    assert store.for_triple(TYPE_TRIPLE) == ()
    assert store.resources == (LORCA,)
    assert store.for_resource(URIRef("https://example.org/other")) == ()


def test_multiple_derivations_are_kept():
    store = ProvenanceStore()
    a = ResourceProvenance(LORCA, "person", "ann-1", "ann-1", Target("b1", 0, 5))
    b = ResourceProvenance(LORCA, "person", "ann-2", "ann-2", Target("b3", 4, 9))
    c = ResourceProvenance(LORCA, "author", "ann-1", "ann-1", Target("b1", 0, 5))
    for rec in (a, b, c, a):  # exact duplicate recorded once
        store.add_resource(rec)
    assert store.for_resource(LORCA) == (a, b, c)

    t1 = TripleProvenance(TYPE_TRIPLE, "person", "ann-1", "ann-1", Target("b1", 0, 5))
    t2 = TripleProvenance(TYPE_TRIPLE, "person", "ann-2", "ann-2", Target("b3", 4, 9))
    store.add_triple(t1)
    store.add_triple(t2)
    store.add_triple(t1)
    assert store.for_triple(TYPE_TRIPLE) == (t1, t2)
    assert store.triples == (TYPE_TRIPLE,)
    assert len(store.triple_records()) == 2


def test_tei_node_index():
    store = ProvenanceStore()
    store.add_resource(ResourceProvenance(LORCA, "person", "ann-1"))
    store.add_triple(TripleProvenance(NAME_TRIPLE, "person", "ann-1"))
    store.add_triple(TripleProvenance(NAME_TRIPLE, "alias", "ann-1"))
    store.add_resource(ResourceProvenance(LORCA, "person", "ann-2"))
    assert len(store.for_tei_node("ann-1")) == 3
    assert store.rules_for_tei_node("ann-1") == {"person", "alias"}
    assert store.rules_for_tei_node("ann-2") == {"person"}
    assert store.for_tei_node("nope") == ()


def test_optional_source_fields():
    rec = ResourceProvenance(LORCA, "block-rule", "b1")
    assert rec.annotation_id is None and rec.source_target is None
