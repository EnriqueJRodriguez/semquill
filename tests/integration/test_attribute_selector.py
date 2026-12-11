"""Exact attribute selectors in mappings: parsing, matching, additivity, provenance."""

import json

import pytest
from rdflib import RDF, Literal, URIRef

from semquill.domain.annotation import Target
from semquill.domain.artifacts import Artifact as A
from semquill.domain.artifacts import ArtifactState as S
from semquill.domain.mapping import AttributeMatch, MappingError
from semquill.domain.profile import AttributeSpec, ProfileRule
from semquill.domain.source import Block, BlockType, SourceDocument
from semquill.mapping.serialization import mapping_from_dict, mapping_to_dict
from semquill.project.project import Project
from semquill.validation.shapes import ShapesGraph

from dataclasses import replace

from semquill.profiles.capabilities import TYPED_CATALOGUE
from semquill.profiles.loader import builtin_profile


def typed(*rules):
    return replace(builtin_profile(), id="typed", schema_path=TYPED_CATALOGUE.schema_path,
                   rules=rules)


def mention(rid, value):
    return ProfileRule(rid, rid, "rs", rid, (AttributeSpec("type", fixed=value),
                                             AttributeSpec("ref")))


TYPED = typed(mention("person-mention", "person"), mention("place-mention", "place"))

BASE = "https://example.org/typed-letters/"
SCHEMA = "https://schema.org/"
CLARA, TOLEDO = URIRef(BASE + "clara"), URIRef(BASE + "toledo")


def rule(rid, cls, match=None, **extra):
    data = {"id": rid, "element": "rs", "subject": {"source": "attribute", "attribute": "ref"},
            "types": [cls], "properties": [{"predicate": "schema:name", "source": "text"}]}
    if match:
        data["match"] = {"attribute": "type", "equals": match}
    data.update(extra)
    return data


def mapping(*rules):
    return mapping_from_dict({"id": "m", "version": "1", "base": BASE,
                              "namespaces": {"schema": SCHEMA}, "rules": list(rules)})


SELECTING = mapping(rule("person-reference", "schema:Person", "person"),
                    rule("place-reference", "schema:Place", "place"))


def project(m=SELECTING, profile=TYPED, extra=()):
    source = SourceDocument("d", "l.txt", "text/plain", "txt", "1", "sha256:0", (
        Block("b1", BlockType.PARAGRAPH, "Estimada Clara, escribo desde Toledo.", 0),))
    p = Project(source, profile, mapping=m)
    clara = p.annotate(Target("b1", 9, 14), "person-mention", {"ref": "#clara"})
    toledo = p.annotate(Target("b1", 30, 36), "place-mention", {"ref": "#toledo"})
    for target, type_, props in extra:
        p.annotate(target, type_, props)
    p.generate_tei()
    p.generate_rdf()
    return p, clara, toledo


def s(local):
    return URIRef(SCHEMA + local)


# --- model and serialization ----------------------------------------------------------
@pytest.mark.parametrize("attribute, equals, message", [
    ("bad name", "x", "not a valid attribute name"),
    ("id", "x", "xml:id cannot be used"),
    ("type", "", "value to match is empty"),
])
def test_invalid_selectors_are_rejected(attribute, equals, message):
    with pytest.raises(MappingError, match=message):
        AttributeMatch(attribute, equals)


@pytest.mark.parametrize("match, message", [
    ({"attribute": "type", "operator": "contains", "equals": "per"},
     "only exact matching is supported"),
    ({"attribute": "type", "regex": "pers.*"}, "only exact matching is supported"),
    ({"attribute": "type"}, "missing key(s) ['equals']"),
    ("rs[@type='person']", "expected an object"),
    ({"attribute": "@type", "equals": "person"}, "not a valid attribute name"),
])
def test_malformed_selectors_in_json_are_rejected(match, message):
    data = rule("r", "schema:Person")
    data["match"] = match
    with pytest.raises(MappingError) as exc:
        mapping(data)
    assert message in str(exc.value)


def test_selectors_round_trip_and_legacy_rules_are_unchanged():
    data = mapping_to_dict(SELECTING)
    assert data["rules"][0]["match"] == {"attribute": "type", "equals": "person"}
    assert mapping_from_dict(json.loads(json.dumps(data))) == SELECTING
    legacy = mapping(rule("any", "schema:Thing"))
    assert "match" not in mapping_to_dict(legacy)["rules"][0]
    assert SELECTING.rules[0].selector == 'rs[@type="person"]'
    assert legacy.rules[0].selector == "rs"


# --- matching semantics ---------------------------------------------------------------
def test_each_rule_matches_only_its_type():
    p, clara, toledo = project()
    assert set(p.rdf) == {(CLARA, RDF.type, s("Person")), (CLARA, s("name"), Literal("Clara")),
                          (TOLEDO, RDF.type, s("Place")),
                          (TOLEDO, s("name"), Literal("Toledo"))}
    (c,) = p.provenance.for_resource(CLARA)
    (t,) = p.provenance.for_resource(TOLEDO)
    assert (c.mapping_rule_id, c.annotation_id) == ("person-reference", clara.id)
    assert (t.mapping_rule_id, t.annotation_id) == ("place-reference", toledo.id)


def test_missing_attribute_does_not_satisfy_a_selector():
    profile = typed(ProfileRule("person-mention", "person-mention", "rs", "P",
                                (AttributeSpec("type", fixed="person"), AttributeSpec("ref"))),
                    ProfileRule("place-mention", "place-mention", "rs", "Pl",
                                (AttributeSpec("type", fixed="place"), AttributeSpec("ref"))),
                    ProfileRule("untyped", "untyped", "rs", "Untyped", (AttributeSpec("ref"),)))
    p, _, _ = project(profile=profile,
                      extra=[(Target("b1", 0, 8), "untyped", {"ref": "#estimada"})])
    assert URIRef(BASE + "estimada") not in set(p.rdf.subjects())


def test_rule_without_selector_keeps_element_only_matching():
    p, _, _ = project(mapping(rule("any-reference", "schema:Thing")))
    assert {o for _, _, o in p.rdf.triples((None, RDF.type, None))} == {s("Thing")}
    assert set(p.rdf.subjects(RDF.type, s("Thing"))) == {CLARA, TOLEDO}


def test_several_matching_rules_are_additive_and_keep_all_provenance():
    m = mapping(rule("any-reference", "schema:Thing"),
                rule("person-reference", "schema:Person", "person"),
                rule("place-reference", "schema:Place", "place"))
    p, clara, _ = project(m)
    assert set(p.rdf.objects(CLARA, RDF.type)) == {s("Thing"), s("Person")}
    # the identical name triple comes from two rules: one triple, two derivations
    name = (CLARA, s("name"), Literal("Clara"))
    assert len([t for t in p.rdf if t == name]) == 1
    assert {r.mapping_rule_id for r in p.provenance.for_triple(name)} == {
        "any-reference", "person-reference"}
    assert {r.mapping_rule_id for r in p.provenance.for_resource(CLARA)} == {
        "any-reference", "person-reference"}
    assert "place-reference" not in {r.mapping_rule_id for r in p.provenance.for_resource(CLARA)}


def test_origins_show_the_selector_of_the_matching_rule():
    p, clara, _ = project()
    shapes = ShapesGraph.from_bytes(b"""@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix schema: <https://schema.org/> .
<https://shapes.example/S> a sh:NodeShape ; sh:targetClass schema:Person ;
    sh:property [ sh:path schema:identifier ; sh:minCount 1 ] .""", "s.ttl")
    p.set_shapes(shapes)
    (result,) = p.validate_shacl().results
    (trace,) = result.trace_targets
    origin = p.origin(trace)
    assert (origin.passage, origin.mapping_rule_id, origin.mapping_selector) == (
        "Clara", "person-reference", 'rs[@type="person"]')


def test_repair_guidance_ignores_rules_that_did_not_match():
    # Only the place rule reads @ref into schema:identifier. A Person without an
    # identifier must not get @ref suggested: that rule never matched Clara.
    m = mapping(rule("person-reference", "schema:Person", "person"),
                rule("place-reference", "schema:Place", "place", properties=[
                    {"predicate": "schema:name", "source": "text"},
                    {"predicate": "schema:identifier", "source": "attribute",
                     "attribute": "ref"}]))
    p, _, _ = project(m)
    p.set_shapes(ShapesGraph.from_bytes(b"""@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix schema: <https://schema.org/> .
<https://shapes.example/S> a sh:NodeShape ; sh:targetClass schema:Person ;
    sh:property [ sh:path schema:identifier ; sh:minCount 1 ] .""", "s.ttl"))
    (result,) = p.validate_shacl().results
    repair = p.diagnose(result).repair
    assert repair.candidates == () and "No rule of the active mapping" in repair.note


def test_mapping_and_profile_changes_invalidate_dependent_artifacts():
    p, _, _ = project()
    p.set_shapes(ShapesGraph.from_bytes(b"@prefix sh: <http://www.w3.org/ns/shacl#> .", "e.ttl"))
    p.validate_tei()
    p.validate_shacl()
    p.set_mapping(mapping(rule("any-reference", "schema:Thing")))
    assert (p.state(A.RDF), p.state(A.SHACL_VALIDATION), p.state(A.TEI)) == (
        S.STALE, S.STALE, S.CURRENT)
    p.set_profile(TYPED)
    assert (p.state(A.TEI), p.state(A.TEI_VALIDATION)) == (S.STALE, S.STALE)
