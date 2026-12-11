"""Traceability indicator: distinct generated triples with at least one
recorded derivation (generic: plain rdflib graphs and provenance records, no
profile, mapping or ontology)."""

from rdflib import Graph, Literal, URIRef

from semquill.provenance.store import ProvenanceStore, TripleProvenance
from semquill.provenance.trace import traceability

EX = "http://example.org/"
T1 = (URIRef(EX + "a"), URIRef(EX + "p"), Literal("x"))
T2 = (URIRef(EX + "a"), URIRef(EX + "q"), URIRef(EX + "b"))
T3 = (URIRef(EX + "b"), URIRef(EX + "p"), Literal("y"))


def graph(*triples):
    g = Graph()
    for t in triples:
        g.add(t)
    return g


def store(*records):
    s = ProvenanceStore()
    for r in records:
        s.add_triple(r)
    return s


def test_complete_traceability():
    t = traceability(graph(T1, T2), store(TripleProvenance(T1, "r1", "n1", "a1"),
                                          TripleProvenance(T2, "r2", "n2", "a2")))
    assert (t.total, t.traced, t.untraced, t.multiple) == (2, 2, (), 0)
    assert t.percent == 100 and t.complete


def test_partial_traceability_names_the_untraced_triples():
    t = traceability(graph(T1, T2, T3), store(TripleProvenance(T1, "r1", "n1", "a1")))
    assert (t.total, t.traced) == (3, 1) and not t.complete
    assert set(t.untraced) == {T2, T3}
    assert round(t.percent, 1) == 33.3


def test_empty_graph_is_not_applicable():
    t = traceability(Graph(), ProvenanceStore())
    assert (t.total, t.traced, t.percent, t.complete) == (0, 0, None, False)


def test_a_triple_with_several_derivations_counts_once():
    t = traceability(graph(T1), store(TripleProvenance(T1, "r1", "n1", "a1"),
                                      TripleProvenance(T1, "r1", "n2", "a2"),
                                      TripleProvenance(T1, "r2", "n1", "a1")))
    assert (t.total, t.traced, t.multiple, t.percent) == (1, 1, 1, 100)


def test_provenance_without_annotation_or_passage_counts():
    """An entity without mention: TEI node + rule, no annotation, no source span."""
    t = traceability(graph(T1), store(TripleProvenance(T1, "r1", "ent-1")))
    assert t.complete


def test_provenance_of_triples_not_in_the_graph_is_ignored():
    t = traceability(graph(T1), store(TripleProvenance(T1, "r1", "n1"),
                                      TripleProvenance(T3, "r1", "n3")))
    assert (t.total, t.traced) == (1, 1)
