"""Boundary: TEI + SemanticMapping -> RDF graph + provenance."""

import pytest
from lxml import etree
from rdflib import RDF, Graph, Literal, URIRef
from rdflib.compare import isomorphic

from semquill.domain.annotation import AnnotationSet, Target
from semquill.domain.mapping import MappingRule, PropertyRule, SubjectRule
from semquill.domain.source import Block, BlockType, SourceDocument
from semquill.mapping.serialization import mapping_from_dict
from semquill.profiles.loader import builtin_profile
from semquill.rdf.executor import MappingExecutionError, execute_mapping
from semquill.rdf.export import to_turtle, write_turtle
from semquill.tei.document import XML_ID
from semquill.tei.generator import generate_tei

SCHEMA = "https://schema.org/"
CRM = "http://www.cidoc-crm.org/cidoc-crm/"
BASE = "https://example.org/id/"
LORCA = URIRef(BASE + "lorca")

TEXT = (
    "Federico García Lorca was born in Fuente Vaqueros in 1898.",
    "Later, Federico García Lorca moved to Madrid.",
)


@pytest.fixture
def source():
    return SourceDocument("doc", "lorca.txt", "text/plain", "txt", "1", "sha256:0", tuple(
        Block(f"b{i + 1}", BlockType.PARAGRAPH, t, i) for i, t in enumerate(TEXT)
    ))


def span(source, block_id, text):
    start = source.block(block_id).text.index(text)
    return Target(block_id, start, start + len(text))


@pytest.fixture
def annotated(source):
    anns = AnnotationSet(source, builtin_profile())
    a = {
        "lorca1": anns.create(span(source, "b1", "Federico García Lorca"), "person", {"ref": "#lorca"}),
        "place": anns.create(span(source, "b1", "Fuente Vaqueros"), "place"),
        "year": anns.create(span(source, "b1", "1898"), "date", {"when": "1898"}),
        "lorca2": anns.create(span(source, "b2", "Federico García Lorca"), "person", {"ref": "#lorca"}),
    }
    return anns, a


@pytest.fixture
def tei(source, annotated):
    return generate_tei(source, annotated[0], builtin_profile())


def mapping(**rule_overrides):
    person = {
        "id": "person",
        "element": "persName",
        "subject": {"source": "attribute", "attribute": "ref"},
        "types": ["schema:Person"],
        "properties": [{"predicate": "schema:name", "source": "text"}],
    }
    person.update(rule_overrides)
    return mapping_from_dict({
        "id": "m", "version": "1", "base": BASE,
        "namespaces": {"schema": SCHEMA, "crm": CRM, "xsd": "http://www.w3.org/2001/XMLSchema#"},
        "rules": [person],
    })


def test_selects_only_mapped_tei_elements(tei):
    g = execute_mapping(tei, mapping()).graph
    assert set(g.subjects()) == {LORCA}  # placeName/date not mapped
    assert (LORCA, RDF.type, URIRef(SCHEMA + "Person")) in g
    assert (LORCA, URIRef(SCHEMA + "name"), Literal("Federico García Lorca")) in g
    assert len(g) == 2


def test_selection_is_tei_namespace_only(tei):
    p = tei.root.find(".//{http://www.tei-c.org/ns/1.0}body/{http://www.tei-c.org/ns/1.0}p")
    foreign = etree.SubElement(p, "{https://other.example/ns}persName", ref="#ghost")
    foreign.set(XML_ID, "foreign-1")
    g = execute_mapping(tei, mapping()).graph
    assert URIRef(BASE + "ghost") not in set(g.subjects())


def test_changing_mapping_changes_class_not_tei(tei):
    before = etree.tostring(tei.tree, method="c14n")
    a = execute_mapping(tei, mapping()).graph
    b = execute_mapping(tei, mapping(types=["crm:E21_Person"])).graph
    assert (LORCA, RDF.type, URIRef(SCHEMA + "Person")) in a
    assert (LORCA, RDF.type, URIRef(CRM + "E21_Person")) in b
    assert (LORCA, RDF.type, URIRef(SCHEMA + "Person")) not in b
    assert etree.tostring(tei.tree, method="c14n") == before


def test_subjects_are_deterministic(tei):
    first = execute_mapping(tei, mapping()).graph
    second = execute_mapping(tei, mapping()).graph
    assert set(first) == set(second)
    assert not any(isinstance(t, type(None)) for t in first.subjects())


def test_xml_id_subjects(tei, annotated):
    _, a = annotated
    m = mapping().with_rule(
        MappingRule("place", "placeName", SubjectRule("xml_id"), ("schema:Place",))
    )
    g = execute_mapping(tei, m).graph
    assert (URIRef(BASE + a["place"].id), RDF.type, URIRef(SCHEMA + "Place")) in g


def test_attribute_values_literal_typed_and_iri(tei):
    m = mapping(properties=[
        {"predicate": "schema:name", "source": "text"},
        {"predicate": "schema:identifier", "source": "attribute", "attribute": "ref"},
        {"predicate": "schema:sameAs", "source": "attribute", "attribute": "ref", "term": "iri"},
        {"predicate": "schema:birthDate", "source": "attribute", "attribute": "when",
         "datatype": "xsd:date"},
    ])
    g = execute_mapping(tei, m).graph
    assert (LORCA, URIRef(SCHEMA + "identifier"), Literal("#lorca")) in g
    assert (LORCA, URIRef(SCHEMA + "sameAs"), LORCA) in g
    # persName has no @when: no birthDate triple (later a SHACL missing-property case)
    assert not list(g.objects(LORCA, URIRef(SCHEMA + "birthDate")))
    date_rule = MappingRule("date", "date", SubjectRule("xml_id"), (), (
        PropertyRule("schema:startDate", "attribute", "when", datatype="xsd:gYear"),
    ))
    g2 = execute_mapping(tei, mapping().with_rule(date_rule)).graph
    years = list(g2.objects(None, URIRef(SCHEMA + "startDate")))
    assert years == [Literal("1898", datatype=URIRef("http://www.w3.org/2001/XMLSchema#gYear"))]


def test_missing_subject_attribute_fails(source):
    anns = AnnotationSet(source, builtin_profile())
    anns.create(span(source, "b1", "Federico García Lorca"), "person")  # no @ref
    doc = generate_tei(source, anns, builtin_profile())
    with pytest.raises(MappingExecutionError, match="@ref"):
        execute_mapping(doc, mapping())


@pytest.mark.parametrize("ref", ["lorca", "#", "unknown:x", "has space"])
def test_unresolvable_subject_fails(source, ref):
    anns = AnnotationSet(source, builtin_profile())
    anns.create(span(source, "b1", "Federico García Lorca"), "person", {"ref": ref})
    doc = generate_tei(source, anns, builtin_profile())
    with pytest.raises(MappingExecutionError):
        execute_mapping(doc, mapping())


def test_header_is_not_selected(tei):
    m = mapping().with_rule(MappingRule("title", "title", SubjectRule("xml_id"), ("schema:Thing",)))
    g = execute_mapping(tei, m).graph
    assert not list(g.subjects(RDF.type, URIRef(SCHEMA + "Thing")))


def test_untraceable_selection_fails(tei):
    p = tei.root.find(".//{http://www.tei-c.org/ns/1.0}body/{http://www.tei-c.org/ns/1.0}p")
    etree.SubElement(p, "{http://www.tei-c.org/ns/1.0}persName", ref="#anon")  # no xml:id
    with pytest.raises(MappingExecutionError, match="xml:id"):
        execute_mapping(tei, mapping())


def test_turtle_round_trip_is_isomorphic(tei, tmp_path):
    g = execute_mapping(tei, mapping()).graph
    reparsed = Graph().parse(data=to_turtle(g), format="turtle")
    assert isomorphic(g, reparsed)
    write_turtle(g, tmp_path / "out.ttl")
    assert isomorphic(g, Graph().parse(tmp_path / "out.ttl", format="turtle"))
    assert "@prefix schema: <https://schema.org/>" in to_turtle(g)


def test_resource_provenance(tei, annotated):
    _, a = annotated
    prov = execute_mapping(tei, mapping()).provenance
    records = prov.for_resource(LORCA)
    # Two TEI nodes derive the same resource: both derivations kept.
    assert {r.tei_node_id for r in records} == {a["lorca1"].id, a["lorca2"].id}
    for r in records:
        assert r.mapping_rule_id == "person"
        assert tei.node(r.tei_node_id) is not None
        ann = a["lorca1"] if r.annotation_id == a["lorca1"].id else a["lorca2"]
        assert r.annotation_id == ann.id
        assert r.source_target == ann.target


def test_triple_provenance(tei, annotated, source):
    _, a = annotated
    result = execute_mapping(tei, mapping())
    type_triple = (LORCA, RDF.type, URIRef(SCHEMA + "Person"))
    records = result.provenance.for_triple(type_triple)
    assert {r.tei_node_id for r in records} == {a["lorca1"].id, a["lorca2"].id}
    for r in records:
        assert r.mapping_rule_id == "person"
        block = source.block(r.source_target.block_id)
        assert block.text[r.source_target.start:r.source_target.end] == "Federico García Lorca"
    # every triple in the graph has provenance, and nothing else does
    assert set(result.graph) == set(result.provenance.triples)
    assert set(result.graph.subjects()) == set(result.provenance.resources)


def test_tei_node_to_mapping_rule(tei, annotated):
    _, a = annotated
    m = mapping().with_rule(MappingRule(
        "agent", "persName", SubjectRule("attribute", "ref"), ("schema:Thing",)))
    prov = execute_mapping(tei, m).provenance
    assert prov.rules_for_tei_node(a["lorca1"].id) == {"person", "agent"}
    assert prov.rules_for_tei_node(a["place"].id) == set()


def test_block_level_selection_has_no_fabricated_source(tei):
    m = mapping().with_rule(MappingRule("para", "p", SubjectRule("xml_id"), ("schema:CreativeWork",)))
    prov = execute_mapping(tei, m).provenance
    rec = prov.for_resource(URIRef(BASE + "b1"))[0]
    assert rec.tei_node_id == "b1"
    assert rec.annotation_id is None and rec.source_target is None
