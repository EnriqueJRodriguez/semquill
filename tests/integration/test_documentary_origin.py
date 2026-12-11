"""Structured documentary origins, mapping attribute uses and verified repairs."""

from rdflib import URIRef

from semquill.domain.mapping import AttributeUse
from semquill.mapping.serialization import load_mapping
from semquill.validation.result import TraceTarget

from test_validation_diagnosis import NAME, only_result, project, shapes

DATA = __import__("pathlib").Path(__file__).parents[1] / "competency" / "data"
DATATYPE = shapes("""
ex:S a sh:NodeShape ; sh:targetClass schema:Person ;
    sh:property [ sh:path schema:birthDate ; sh:datatype xsd:date ] .""")


def test_attribute_uses_come_from_the_mapping():
    m = load_mapping(DATA / "birth_date_mapping.json")
    assert m.attribute_uses("persName", "when") == (
        AttributeUse("person", "property", "schema:birthDate", "literal", "xsd:gYear"),)
    assert m.attribute_uses("persName", "ref") == (AttributeUse("person", "subject"),)
    assert m.attribute_uses("placeName", "when") == ()
    assert m.attribute_uses("date", "when") == ()  # no rule for <date>


def test_resource_provenance_origin():
    p, (person,) = project((0, {"ref": "#lorca"}))
    (trace,) = only_result(p).trace_targets
    o = p.origin(trace)
    assert (o.passage, o.annotation_id, o.annotation_label, o.tei_element) == (
        NAME, person.id, "Personal name", "persName")
    assert (o.tei_node_id, o.mapping_rule_id, o.via) == (person.id, "person", "resource")
    assert o.source_target == person.target and o.trace is trace


def test_triple_provenance_origin():
    p, (person,) = project((0, {"ref": "#lorca", "when": "1898"}), s=DATATYPE)
    (trace,) = only_result(p).trace_targets
    o = p.origin(trace)
    assert (o.via, o.annotation_id, o.mapping_rule_id) == ("triple", person.id, "person")


def test_every_origin_is_kept():
    p, anns = project((0, {"ref": "#lorca"}), (1, {"ref": "#lorca"}))
    origins = [p.origin(t) for t in only_result(p).trace_targets]
    assert {o.annotation_id for o in origins} == {a.id for a in anns}
    assert {o.source_target.block_id for o in origins} == {"b1", "b2"}


def test_unavailable_parts_are_not_fabricated():
    p, (person,) = project((0, {"ref": "#lorca"}))
    gone = p.origin(TraceTarget("annotation", "ann-gone"))
    assert (gone.passage, gone.annotation_label, gone.tei_element, gone.mapping_rule_id,
            gone.via, gone.tei_node_id) == (None, None, None, None, None, None)
    block = p.origin(TraceTarget("block", "b1"))  # Relax NG block-level error
    assert block.tei_element == "p" and block.annotation_id is None
    assert block.passage.startswith(NAME) and block.mapping_rule_id is None

    trace = only_result(p).trace_targets[0]
    p.modify_annotation(person.id, properties={"ref": "#lorca", "when": "1898"})
    stale = p.origin(trace)  # TEI is stale: its element is not reported
    assert stale.tei_element is None and stale.passage == NAME


def test_verified_repair_requires_evidence():
    p, (person,) = project((0, {"ref": "#lorca"}))
    original = only_result(p)
    (candidate,) = p.diagnose(original).repair.candidates
    p.modify_annotation(person.id, properties={"ref": "#lorca", "when": "1898"})
    p.generate_tei()
    p.generate_rdf()
    p.validate_shacl()
    v = p.verify_repair(candidate, original, "1898")
    assert (v.passage, v.attribute, v.value, v.predicate_curie, v.mapping_rule_id) == (
        NAME, "when", "1898", "schema:birthDate", "person")
    assert v.rdf_value == '"1898"^^<http://www.w3.org/2001/XMLSchema#gYear>'
    assert v.conforms and v.remaining_results == 0
    assert p.verify_repair(candidate, original, "1899") is None  # value not entered


def test_no_verification_while_the_violation_remains():
    p, (person,) = project((0, {"ref": "#lorca"}))
    original = only_result(p)
    (candidate,) = p.diagnose(original).repair.candidates
    p.validate_shacl()  # nothing changed
    assert p.verify_repair(candidate, original, "1898") is None


def test_no_verification_for_unrelated_success():
    # Only the shapes change (they stop requiring birthDate): validation passes,
    # but no edited value produced RDF, so nothing is verified.
    p, (person,) = project((0, {"ref": "#lorca"}))
    original = only_result(p)
    (candidate,) = p.diagnose(original).repair.candidates
    p.set_shapes(shapes("ex:S a <http://www.w3.org/ns/shacl#NodeShape> ."))
    p.generate_rdf()
    assert p.validate_shacl().conforms
    assert p.verify_repair(candidate, original, "1898") is None
    assert URIRef("https://schema.org/birthDate") not in set(p.rdf.predicates())


def test_value_suppliers_are_never_verified():
    p, (person,) = project((0, {"ref": "#lorca", "when": "1898"}), s=DATATYPE)
    original = only_result(p)
    (supplier,) = p.diagnose(original).repair.candidates
    assert p.verify_repair(supplier, original, "1898") is None
