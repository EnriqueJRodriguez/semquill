"""Boundary: RDF + provenance + SHACL -> validation results traced to the source."""

import pytest
from rdflib import SH, Literal, URIRef

from semquill.domain.annotation import AnnotationSet, Target
from semquill.domain.source import Block, BlockType, SourceDocument
from semquill.mapping.serialization import mapping_from_dict
from semquill.profiles.loader import builtin_profile
from semquill.provenance.store import ProvenanceStore, ResourceProvenance, TripleProvenance
from semquill.provenance.trace import trace_report, trace_result
from semquill.rdf.executor import execute_mapping
from semquill.tei.generator import generate_tei
from semquill.validation.result import Layer, Severity, TraceTarget, ValidationResult
from semquill.validation.shacl import validate_shacl
from semquill.validation.shapes import ShapesGraph

SCHEMA = "https://schema.org/"
LORCA = URIRef("https://example.org/id/lorca")
NAME = "Federico García Lorca"

MAPPING = mapping_from_dict({
    "id": "m", "version": "1", "base": "https://example.org/id/",
    "namespaces": {"schema": SCHEMA},
    "rules": [{"id": "person", "element": "persName",
               "subject": {"source": "attribute", "attribute": "ref"},
               "types": ["schema:Person"],
               "properties": [{"predicate": "schema:name", "source": "text"}]}],
})


def shapes(body: str) -> ShapesGraph:
    return ShapesGraph.from_bytes((
        "@prefix sh: <http://www.w3.org/ns/shacl#> .\n"
        "@prefix schema: <https://schema.org/> .\n"
        "@prefix ex: <https://example.org/shapes#> .\n" + body
    ).encode("utf-8"), "shapes.ttl")


BIRTH_DATE_REQUIRED = shapes("""
ex:PersonShape a sh:NodeShape ; sh:targetClass schema:Person ;
    sh:property [ sh:path schema:birthDate ; sh:minCount 1 ] .
""")
SHORT_NAME = shapes("""
ex:PersonShape a sh:NodeShape ; sh:targetClass schema:Person ;
    sh:property [ sh:path schema:name ; sh:maxLength 10 ] .
""")


@pytest.fixture
def source():
    return SourceDocument("doc", "lorca.txt", "text/plain", "txt", "1", "sha256:0", (
        Block("b1", BlockType.PARAGRAPH, f"{NAME} nació en Fuente Vaqueros en 1898.", 0),
        Block("b2", BlockType.PARAGRAPH, f"Poemas de {NAME}.", 1),
    ))


def pipeline(source, *mentions):
    anns = AnnotationSet(source, builtin_profile())
    created = []
    for block_id in mentions:
        start = source.block(block_id).text.index(NAME)
        created.append(anns.create(Target(block_id, start, start + len(NAME)), "person", {"ref": "#lorca"}))
    tei = generate_tei(source, anns, builtin_profile())
    return tei, execute_mapping(tei, MAPPING), created


def test_missing_property_traces_through_resource_provenance(source):
    tei, result, (ann,) = pipeline(source, "b1")
    report = trace_report(validate_shacl(result.graph, BIRTH_DATE_REQUIRED), result.provenance)
    assert report.conforms is False
    (r,) = report.results
    assert r.focus_node == LORCA
    assert r.result_path == URIRef(SCHEMA + "birthDate")
    assert r.constraint == str(SH.MinCountConstraintComponent)
    # no offending triple exists ...
    assert not list(result.graph.objects(LORCA, URIRef(SCHEMA + "birthDate")))
    # ... yet the violation reaches the source via resource provenance
    t = r.trace_target
    assert t.via == "resource"
    assert t.kind == "annotation" and t.id == ann.id
    assert t.tei_node_id == tei.annotation_to_xml_id[ann.id]
    assert tei.node(t.tei_node_id).tag.endswith("persName")
    assert t.mapping_rule_id == "person"
    assert t.source_target == ann.target
    block = source.block(t.source_target.block_id)
    assert block.text[t.source_target.start:t.source_target.end] == NAME


def test_existing_value_traces_through_triple_provenance(source):
    tei, result, (ann,) = pipeline(source, "b1")
    report = trace_report(validate_shacl(result.graph, SHORT_NAME), result.provenance)
    (r,) = report.results
    assert r.value == Literal(NAME)
    triple = (r.focus_node, r.result_path, r.value)
    assert triple in result.graph
    assert result.provenance.for_triple(triple)
    assert r.trace_target.via == "triple"
    assert r.trace_target.id == ann.id
    assert r.trace_target.source_target == ann.target


def test_multiple_derivations_are_all_candidates(source):
    tei, result, anns = pipeline(source, "b1", "b2")
    report = trace_report(validate_shacl(result.graph, BIRTH_DATE_REQUIRED), result.provenance)
    (r,) = report.results  # one resource, one violation ...
    assert r.trace_target is None  # ... but its origin is not unique
    assert {t.id for t in r.trace_targets} == {a.id for a in anns}
    assert {t.source_target for t in r.trace_targets} == {a.target for a in anns}
    assert all(t.via == "resource" for t in r.trace_targets)


def test_violation_without_provenance_stays_visible(source):
    tei, result, _ = pipeline(source, "b1")
    untraceable = shapes("""
        ex:NobodyShape a sh:NodeShape ; sh:targetNode <https://example.org/id/nobody> ;
            sh:property [ sh:path schema:name ; sh:minCount 1 ] .
    """)
    report = trace_report(validate_shacl(result.graph, untraceable), result.provenance)
    assert report.conforms is False
    (r,) = report.results
    assert r.focus_node == URIRef("https://example.org/id/nobody")
    assert r.trace_targets == () and r.trace_target is None


# --- trace algorithm on synthetic provenance ----------------------------------


def shacl_result(**kw):
    return ValidationResult(Layer.SHACL, Severity.VIOLATION, "m", str(LORCA), focus_node=LORCA, **kw)


def test_value_without_triple_provenance_falls_back_to_resource():
    store = ProvenanceStore()
    store.add_resource(ResourceProvenance(LORCA, "person", "ann-1", "ann-1", Target("b1", 0, 5)))
    r = shacl_result(result_path=URIRef(SCHEMA + "name"), value=Literal("not derived"))
    (t,) = trace_result(r, store)
    assert t.via == "resource" and t.id == "ann-1"


def test_non_iri_path_falls_back_to_resource():
    from rdflib import BNode

    store = ProvenanceStore()
    store.add_resource(ResourceProvenance(LORCA, "person", "ann-1"))
    store.add_triple(TripleProvenance((LORCA, URIRef(SCHEMA + "name"), Literal("x")), "person", "ann-2"))
    r = shacl_result(result_path=BNode(), value=Literal("x"))
    assert [t.id for t in trace_result(r, store)] == ["ann-1"]


def test_tei_node_without_annotation_is_not_given_a_source():
    store = ProvenanceStore()
    store.add_resource(ResourceProvenance(LORCA, "para", "b1"))
    (t,) = trace_result(shacl_result(), store)
    assert t == TraceTarget("tei_node", "b1", "b1", None, "para", "resource")


def test_result_without_focus_node_has_no_trace():
    r = ValidationResult(Layer.SHACL, Severity.VIOLATION, "m", None)
    assert trace_result(r, ProvenanceStore()) == ()
