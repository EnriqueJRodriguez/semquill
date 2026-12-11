"""Project.diagnose: SHACL shape inspection, explanation and mapping-aware repair guidance."""

import pytest
from rdflib import SH, URIRef

from semquill.domain.annotation import Target
from semquill.domain.artifacts import StaleArtifactError
from semquill.domain.source import Block, BlockType, SourceDocument
from semquill.mapping.serialization import mapping_from_dict
from semquill.profiles.loader import builtin_profile
from semquill.project.project import Project
from semquill.project.repair import MISSING, SUPPLIES
from semquill.validation.shapes import ShapesGraph

NAME = "Federico García Lorca"
LORCA = URIRef("https://example.org/id/lorca")
BIRTH = URIRef("https://schema.org/birthDate")


def mapping(*properties, subject=None, rule_id="person"):
    return mapping_from_dict({
        "id": "m", "version": "1", "base": "https://example.org/id/",
        "namespaces": {"schema": "https://schema.org/",
                       "xsd": "http://www.w3.org/2001/XMLSchema#"},
        "rules": [{"id": rule_id, "element": "persName",
                   "subject": subject or {"source": "attribute", "attribute": "ref"},
                   "types": ["schema:Person"],
                   "properties": [{"predicate": "schema:name", "source": "text"}, *properties]}],
    })


WHEN = {"predicate": "schema:birthDate", "source": "attribute", "attribute": "when",
        "datatype": "xsd:gYear"}


def shapes(body: str) -> ShapesGraph:
    return ShapesGraph.from_bytes((
        "@prefix sh: <http://www.w3.org/ns/shacl#> .\n"
        "@prefix schema: <https://schema.org/> .\n"
        "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n"
        "@prefix ex: <https://example.org/shapes#> .\n" + body).encode(), "shapes.ttl")


NAMED_MIN = shapes("""
ex:PersonShape a sh:NodeShape ; sh:targetClass schema:Person ; sh:property ex:BirthShape .
ex:BirthShape sh:path schema:birthDate ; sh:minCount 1 ; sh:datatype xsd:gYear .
""")
BLANK_MIN = shapes("""
ex:PersonShape a sh:NodeShape ; sh:targetClass schema:Person ;
    sh:property [ sh:path schema:birthDate ; sh:minCount 1 ] .
""")


def project(*mentions, m=None, s=NAMED_MIN):
    """mentions: (block index, properties) for each person mention of NAME."""
    source = SourceDocument("doc", "lorca.txt", "text/plain", "txt", "1", "sha256:0", (
        Block("b1", BlockType.PARAGRAPH, f"{NAME} nació en Fuente Vaqueros en 1898.", 0),
        Block("b2", BlockType.PARAGRAPH, f"Poemas de {NAME}.", 1),
    ))
    p = Project(source, builtin_profile(), mapping=m or mapping(WHEN), shapes=s)
    anns = []
    for block, props in mentions:
        start = source.blocks[block].text.index(NAME)
        anns.append(p.annotate(Target(source.blocks[block].id, start, start + len(NAME)),
                               "person", props))
    p.generate_tei()
    p.generate_rdf()
    return p, anns


def only_result(p):
    (result,) = p.validate_shacl().results
    return result


def test_missing_birth_date_identifies_when_through_the_mapping():
    p, (person,) = project((0, {"ref": "#lorca"}))
    d = p.diagnose(only_result(p))

    # shape: resolved by identity, constraint visible, identifier preserved
    assert d.shape.resolved and d.shape.term == URIRef("https://example.org/shapes#BirthShape")
    assert d.shape.identifier == "ex:BirthShape"
    assert "sh:minCount 1" in d.shape.turtle and "schema:birthDate" in d.shape.turtle
    assert d.shape.parents == ("ex:PersonShape (sh:property)",)
    assert d.result.constraint == str(SH.MinCountConstraintComponent)

    # explanation derived from result + shape parameters
    assert d.explanation.title == "Missing required property"
    assert f"“{NAME}”" in d.explanation.text
    assert "does not have a schema:birthDate value" in d.explanation.text
    assert "at least 1 value" in d.explanation.text

    # repair guidance: exactly the @when field of the person annotation
    (c,) = d.repair.candidates
    assert d.repair.unique == c and d.repair.establishes_cause
    assert (c.kind, c.annotation_id, c.attribute, c.mapping_rule_id) == (
        MISSING, person.id, "when", "person")
    assert (c.tei_element, c.predicate, c.predicate_curie) == ("persName", str(BIRTH),
                                                               "schema:birthDate")
    assert c.tei_node_id == person.id and c.source_target == person.target
    assert c.current_value is None and "currently empty" in c.reason


def test_candidate_follows_the_active_mapping_not_the_predicate_name():
    # Same shapes, mapping reads birthDate from @ref instead (subject from xml:id).
    m = mapping({"predicate": "schema:birthDate", "source": "attribute", "attribute": "ref"},
                subject={"source": "xml_id"}, rule_id="people")
    p, (person,) = project((0, {"when": "1898"}), m=m)
    (c,) = p.diagnose(only_result(p)).repair.candidates
    assert (c.attribute, c.mapping_rule_id, c.annotation_id) == ("ref", "people", person.id)


@pytest.mark.parametrize("prop, note", [
    (None, "No rule of the active mapping"),
    ({"predicate": "schema:birthDate", "source": "attribute", "attribute": "born"},
     "not an editable annotation attribute"),
])
def test_no_supported_candidate_invents_no_field(prop, note):
    m = mapping(*([prop] if prop else []))
    p, _ = project((0, {"ref": "#lorca"}), m=m)
    d = p.diagnose(only_result(p))
    assert d.repair.candidates == () and d.repair.unique is None
    assert note in d.repair.note
    assert d.explanation is not None  # the violation itself is still explained


def test_multiple_candidates_are_all_kept():
    p, anns = project((0, {"ref": "#lorca"}), (1, {"ref": "#lorca"}))
    d = p.diagnose(only_result(p))
    assert {c.annotation_id for c in d.repair.candidates} == {a.id for a in anns}
    assert d.repair.unique is None  # never silently choose one
    assert len(d.result.trace_targets) == 2


def test_filled_attribute_is_not_claimed_as_cause():
    # @when is filled but the mapping reads it under another predicate.
    m = mapping({"predicate": "schema:birthDate", "source": "attribute", "attribute": "when"})
    p, _ = project((0, {"ref": "#lorca", "when": "1898"}),
                   m=m, s=shapes("""
ex:S a sh:NodeShape ; sh:targetClass schema:Person ;
    sh:property [ sh:path schema:deathDate ; sh:minCount 1 ] ."""))
    d = p.diagnose(only_result(p))
    assert d.repair.candidates == ()


def test_existing_value_violation_does_not_claim_unique_cause():
    datatype = shapes("""
ex:S a sh:NodeShape ; sh:targetClass schema:Person ;
    sh:property [ sh:path schema:birthDate ; sh:datatype xsd:date ] .""")
    p, (person,) = project((0, {"ref": "#lorca", "when": "1898"}), s=datatype)
    d = p.diagnose(only_result(p))
    assert d.explanation.title == "Wrong datatype" and "xsd:date" in d.explanation.text
    (c,) = d.repair.candidates
    assert (c.kind, c.attribute, c.current_value) == (SUPPLIES, "when", "1898")
    assert not d.repair.establishes_cause and d.repair.unique is None


def test_max_count_with_several_values_has_no_single_cause():
    max1 = shapes("""
ex:S a sh:NodeShape ; sh:targetClass schema:Person ;
    sh:property [ sh:path schema:birthDate ; sh:maxCount 1 ] .""")
    p, _ = project((0, {"ref": "#lorca", "when": "1898"}),
                   (1, {"ref": "#lorca", "when": "1899"}), s=max1)
    d = p.diagnose(only_result(p))
    assert d.explanation.title == "Too many values"
    assert d.repair.unique is None


def test_blank_node_shape_is_resolved():
    p, _ = project((0, {"ref": "#lorca"}), s=BLANK_MIN)
    d = p.diagnose(only_result(p))
    assert d.shape.resolved and d.shape.is_blank_node
    assert "(blank node)" in d.shape.identifier
    assert "sh:minCount 1" in d.shape.turtle and "ex:PersonShape sh:property [" in d.shape.turtle
    assert d.repair.unique.attribute == "when"


def test_diagnosis_does_not_mutate_the_project():
    p, _ = project((0, {"ref": "#lorca"}))
    result = only_result(p)
    before = (p.annotations, p.mapping, p.states.as_dict(), set(p.rdf), p.shacl_report)
    p.diagnose(result)
    assert (p.annotations, p.mapping, p.states.as_dict(), set(p.rdf), p.shacl_report) == before


def test_stale_or_foreign_results_cannot_be_diagnosed():
    p, (person,) = project((0, {"ref": "#lorca"}))
    result = only_result(p)
    p.modify_annotation(person.id, properties={"ref": "#lorca", "when": "1898"})
    with pytest.raises(StaleArtifactError):
        p.diagnose(result)
    p.generate_tei()
    p.generate_rdf()
    assert p.validate_shacl().conforms
    with pytest.raises(ValueError):
        p.diagnose(result)  # not part of the current report
