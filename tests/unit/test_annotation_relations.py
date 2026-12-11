"""CAP-1: declarative relations between annotations (``@corresp`` + ``reference`` properties)."""

import json

import pytest
from lxml import etree
from rdflib import RDF, URIRef

from semquill.domain.annotation import Target
from semquill.domain.mapping import MappingError, PropertyRule
from semquill.importers.txt import import_txt
from semquill.mapping.serialization import dump_mapping, mapping_from_dict
from semquill.profiles.capabilities import (
    LINKED_CATALOGUE,
    TYPED_CATALOGUE,
    catalogue_for_schema,
    check_profile,
)
from semquill.profiles.loader import profile_from_dict
from semquill.project.persistence import open_project, save_project
from semquill.project.project import Project
from semquill.rdf.executor import RelationError
from semquill.validation.relaxng import validate_tei

EX = "http://example.org/"
ID = "http://example.org/id/"
TEXT = "Yo Pedro vendo a Juan y a Ana la viña de Cangas."


def _profile(schema=LINKED_CATALOGUE.schema_path, relation_attrs=("type", "ref", "corresp")):
    attrs = {"type": {"fixed": "seller"}, "ref": {}, "corresp": {}}
    rules = [
        {"id": "person", "annotation_type": "person", "label": "Person", "element": "persName",
         "attributes": {"ref": {}}},
        {"id": "place", "annotation_type": "place", "label": "Place", "element": "placeName",
         "attributes": {"ref": {}}},
        {"id": "date", "annotation_type": "date", "label": "Date", "element": "date",
         "attributes": {"when": {}}},
    ]
    for t in ("sale", "seller", "buyers", "located"):
        rules.append({"id": t, "annotation_type": t, "label": t, "element": "rs",
                      "attributes": {k: ({"fixed": t} if k == "type" else {})
                                     for k in relation_attrs if k in attrs}})
    return profile_from_dict({"id": "rel", "version": "1", "label": "Relations", "rules": rules}, schema)


def _ref(fixed):
    return {"attribute": "type", "equals": fixed}


def _mapping(extra_props=None, buyers_targets=None, extra_rules=()):
    buyers = {"predicate": "ex:buyer", "source": "reference", "attribute": "corresp", "term": "iri"}
    if buyers_targets is not None:
        buyers["targets"] = buyers_targets
    rules = [
        {"id": "person", "element": "persName", "subject": {"source": "attribute", "attribute": "ref"},
         "types": ["ex:Person"], "properties": []},
        {"id": "sale", "element": "rs", "match": _ref("sale"),
         "subject": {"source": "attribute", "attribute": "ref"}, "types": ["ex:Sale"],
         "properties": [{"predicate": "ex:kind", "source": "constant", "value": "ex:SaleType", "term": "iri"}]},
        {"id": "seller", "element": "rs", "match": _ref("seller"),
         "subject": {"source": "attribute", "attribute": "ref"}, "types": [],
         "properties": [{"predicate": "ex:seller", "source": "reference", "attribute": "corresp",
                         "term": "iri", "targets": ["persName"]},
                        {"predicate": "ex:sold", "source": "reference", "attribute": "corresp",
                         "term": "iri", "inverse": True}] + (extra_props or [])},
        {"id": "buyers", "element": "rs", "match": _ref("buyers"),
         "subject": {"source": "attribute", "attribute": "ref"}, "types": [], "properties": [buyers]},
        *extra_rules,
    ]
    return mapping_from_dict({"id": "m", "version": "1", "base": ID,
                              "namespaces": {"ex": EX, "xsd": "http://www.w3.org/2001/XMLSchema#"},
                              "rules": rules})


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "t.txt"
    path.write_text(TEXT, encoding="utf-8")
    return import_txt(path)


def _span(source, text, n=1):
    (block,) = source.blocks
    start = -1
    for _ in range(n):
        start = block.text.index(text, start + 1)
    return Target(block.id, start, start + len(text))


def _project(source, mapping=None):
    p = Project(source, _profile(), mapping=mapping or _mapping())
    a = {
        "pedro": p.annotate(_span(source, "Pedro"), "person", {"ref": "#pedro"}),
        "juan": p.annotate(_span(source, "Juan"), "person", {"ref": "#juan"}),
        "ana": p.annotate(_span(source, "Ana"), "person", {"ref": "#ana"}),
        "sale": p.annotate(_span(source, "vendo"), "sale", {"ref": "#s1"}),
    }
    return p, a


def _run(p):
    p.generate_tei()
    report = p.validate_tei()
    p.generate_rdf()
    return report


S1, PEDRO, JUAN, ANA = (URIRef(ID + x) for x in ("s1", "pedro", "juan", "ana"))


# ------------------------------------------------------------------ schema, catalogue, profile

def test_linked_schema_is_catalogued_and_old_schemas_are_unchanged():
    assert catalogue_for_schema(LINKED_CATALOGUE.schema_path) is LINKED_CATALOGUE
    assert "corresp" in LINKED_CATALOGUE.elements["rs"].attributes
    assert "corresp" not in TYPED_CATALOGUE.elements["rs"].attributes
    assert check_profile(_profile()) == []


def test_corresp_is_rejected_by_the_typed_schema():
    issues = check_profile(_profile(schema=TYPED_CATALOGUE.schema_path))
    assert issues and all("corresp" in i.message for i in issues)


def test_relax_ng_accepts_pointer_lists(source):
    p, a = _project(source)
    p.annotate(_span(source, "Yo Pedro"), "seller", {"ref": "#s1", "corresp": f"#{a['pedro'].id}"})
    p.annotate(_span(source, "a Juan y a Ana"), "buyers",
               {"ref": "#s1", "corresp": f"#{a['juan'].id} #{a['ana'].id}"})
    assert _run(p).conforms


# ------------------------------------------------------------------ mapping configuration

@pytest.mark.parametrize("prop", [
    {"predicate": "ex:p", "source": "reference", "attribute": "corresp"},                       # not iri
    {"predicate": "ex:p", "source": "reference", "term": "iri"},                                # no attribute
    {"predicate": "ex:p", "source": "reference", "attribute": "corresp", "term": "iri", "datatype": "xsd:string"},
    {"predicate": "ex:p", "source": "reference", "attribute": "corresp", "term": "iri", "value": "x"},
    {"predicate": "ex:p", "source": "reference", "attribute": "corresp", "term": "iri", "targets": ["1bad"]},
    {"predicate": "ex:p", "source": "reference", "attribute": "corresp", "term": "iri", "inverse": "yes"},
    {"predicate": "ex:p", "source": "attribute", "attribute": "ref", "term": "iri", "inverse": True},
    {"predicate": "ex:p", "source": "text", "targets": ["persName"]},
    {"predicate": "ex:p", "source": "constant", "value": "#x", "term": "iri", "inverse": True},
])
def test_invalid_reference_configurations_are_rejected_before_execution(prop):
    with pytest.raises(MappingError):
        _mapping(extra_props=[prop])


def test_reference_properties_round_trip_and_old_json_is_unchanged():
    m = _mapping()
    assert mapping_from_dict(json.loads(dump_mapping(m))) == m
    assert PropertyRule("ex:p", "text").inverse is False and PropertyRule("ex:p", "text").targets == ()
    text = dump_mapping(mapping_from_dict({"id": "m", "version": "1", "namespaces": {"ex": EX},
        "rules": [{"id": "r", "element": "persName", "subject": {"source": "attribute", "attribute": "ref"},
                   "types": ["ex:P"], "properties": [{"predicate": "ex:n", "source": "text"}]}]}))
    assert "inverse" not in text and "targets" not in text


# ------------------------------------------------------------------ execution

def test_relation_between_distinct_resources_with_both_ends_traced(source):
    p, a = _project(source)
    seller = p.annotate(_span(source, "Yo Pedro"), "seller",
                        {"ref": "#s1", "corresp": f"#{a['pedro'].id}"})
    _run(p)
    triple = (S1, URIRef(EX + "seller"), PEDRO)
    assert triple in p.rdf and (PEDRO, URIRef(EX + "sold"), S1) in p.rdf  # inverse
    (rec,) = p.provenance.for_triple(triple)
    assert (rec.mapping_rule_id, rec.annotation_id, rec.target_annotation_id) == ("seller", seller.id, a["pedro"].id)
    assert rec.source_target == seller.target and rec.target_source_target == a["pedro"].target
    # non-relational triples keep empty target fields; the constant (CAP-5) still works
    (rec,) = p.provenance.for_triple((S1, URIRef(EX + "kind"), URIRef(EX + "SaleType")))
    assert rec.target_annotation_id is None


def test_multiple_and_repeated_targets(source):
    p, a = _project(source)
    p.annotate(_span(source, "a Juan y a Ana"), "buyers",
               {"ref": "#s1", "corresp": f"#{a['juan'].id} #{a['ana'].id} #{a['juan'].id}"})
    _run(p)
    buyers = set(p.rdf.objects(S1, URIRef(EX + "buyer")))
    assert buyers == {JUAN, ANA}  # the repeated target gives no duplicate triple
    assert len(p.provenance.for_triple((S1, URIRef(EX + "buyer"), JUAN))) == 1


def test_self_relation_and_cycle_terminate(source):
    p, a = _project(source)
    s1 = p.annotate(_span(source, "Yo Pedro"), "buyers", {"ref": "#pedro"})
    s2 = p.annotate(_span(source, "Juan y a Ana"), "buyers", {"ref": "#juan"})
    p.modify_annotation(s1.id, properties={"ref": "#pedro", "corresp": f"#{s2.id} #{s1.id}"})
    p.modify_annotation(s2.id, properties={"ref": "#juan", "corresp": f"#{s1.id}"})
    _run(p)
    pred = URIRef(EX + "buyer")
    assert {(PEDRO, pred, JUAN), (PEDRO, pred, PEDRO), (JUAN, pred, PEDRO)} <= set(p.rdf)


def test_target_identity_comes_from_the_mapping_not_from_attribute_names(source):
    """A <date> has no @ref; its identity is the xml:id IRI its own rule assigns."""
    date_rule = {"id": "date", "element": "date", "subject": {"source": "xml_id"}, "types": ["ex:TimeSpan"],
                 "properties": []}
    p, a = _project(source, _mapping(extra_rules=[date_rule]))
    date = p.annotate(_span(source, "Cangas"), "date", {"when": "1300"})
    p.annotate(_span(source, "vendo"), "buyers", {"ref": "#s1", "corresp": f"#{date.id}"})
    _run(p)
    assert (S1, URIRef(EX + "buyer"), URIRef(ID + date.id)) in p.rdf


def _error(source, mapping, corresp, span="Yo Pedro", typ="buyers"):
    p, a = _project(source, mapping)
    value = corresp.format(**{k: v.id for k, v in a.items()})
    p.annotate(_span(source, span), typ, {"ref": "#s1", "corresp": value})
    p.generate_tei()
    with pytest.raises(RelationError) as exc:
        p.generate_rdf()
    return exc.value, p


def test_broken_reference_is_reported_at_tei_and_rdf_level(source):
    err, p = _error(source, None, "#ann-missing")
    assert err.kind == "broken-reference" and err.pointer == "#ann-missing"
    report = p.validate_tei()
    assert not report.conforms
    (r,) = [r for r in report.results if r.constraint == "pointer"]
    assert r.trace_target is not None and r.trace_target.kind == "annotation"


def test_external_reference_is_rejected(source):
    err, p = _error(source, None, "http://example.org/x")
    assert err.kind == "external-reference"
    assert [r.constraint for r in p.validate_tei().results] == ["pointer"]


def test_target_without_rdf_identity(source):
    p, a = _project(source)
    place = p.annotate(_span(source, "Cangas"), "place", {"ref": "#cangas"})  # no rule maps placeName
    p.annotate(_span(source, "la viña de Cangas"), "buyers", {"ref": "#s1", "corresp": f"#{place.id}"})
    p.generate_tei()
    with pytest.raises(RelationError) as exc:
        p.generate_rdf()
    assert exc.value.kind == "target-without-iri"


def test_ambiguous_target_identity(source):
    alias = {"id": "alias", "element": "persName", "subject": {"source": "xml_id"}, "types": ["ex:Mention"],
             "properties": []}
    err, _ = _error(source, _mapping(extra_rules=[alias]), "#{juan}")
    assert err.kind == "ambiguous-target"


def test_relation_not_allowed_by_the_configuration(source):
    err, _ = _error(source, _mapping(buyers_targets=["persName"]), "#{sale}")
    assert err.kind == "relation-not-allowed"


def test_missing_link_yields_no_triple_and_is_a_repair_candidate(source):
    from semquill.validation.shapes import ShapesGraph

    shapes = ShapesGraph.from_bytes(b"""
        @prefix sh: <http://www.w3.org/ns/shacl#> . @prefix ex: <http://example.org/> .
        ex:S a sh:NodeShape ; sh:targetClass ex:Sale ;
          sh:property [ sh:path ex:seller ; sh:minCount 1 ] .""", "s.ttl")
    p, a = _project(source)
    seller = p.annotate(_span(source, "Yo Pedro"), "seller", {"ref": "#s1"})  # link not set
    p.set_shapes(shapes)
    _run(p)
    report = p.validate_shacl()
    (result,) = report.results
    guidance = p.diagnose(result).repair
    assert guidance.establishes_cause and guidance.unique.annotation_id == seller.id
    assert guidance.unique.attribute == "corresp"
    p.modify_annotation(seller.id, properties={"ref": "#s1", "corresp": f"#{a['pedro'].id}"})
    _run(p)
    assert p.validate_shacl().conforms


def test_generation_is_deterministic(source):
    graphs = []
    for _ in range(2):
        p, a = _project(source)
        p.annotate(_span(source, "a Juan y a Ana"), "buyers",
                   {"ref": "#s1", "corresp": f"#{a['juan'].id} #{a['ana'].id}"})
        _run(p)
        graphs.append({t for t in p.rdf if t[1] != RDF.type})
    assert graphs[0] == graphs[1]


def test_links_persist_and_old_projects_still_open(source, tmp_path):
    p, a = _project(source)
    link = p.annotate(_span(source, "Yo Pedro"), "seller", {"ref": "#s1", "corresp": f"#{a['pedro'].id}"})
    save_project(p, tmp_path / "proj")
    reopened = open_project(tmp_path / "proj")
    assert reopened.annotation(link.id).properties["corresp"] == f"#{a['pedro'].id}"
    _run(reopened)
    assert (S1, URIRef(EX + "seller"), PEDRO) in reopened.rdf
    tei = etree.fromstring(reopened.tei.to_string().encode("utf-8"))
    (rs,) = tei.xpath("//t:rs[@type='seller']", namespaces={"t": "http://www.tei-c.org/ns/1.0"})
    assert rs.get("corresp") == f"#{a['pedro'].id}"
    assert validate_tei(reopened.tei, reopened.profile.schema_path).conforms
