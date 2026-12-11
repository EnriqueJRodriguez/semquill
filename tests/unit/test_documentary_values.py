"""Regularised forms (L1) and numbers written in words (L2): profile contract 4, the
bundled tei_values.rng schema, TEI generation and reading, persistence, mapping
sources ``regularised`` (with ``fallback``) and ``contained``, and provenance."""

import json
from dataclasses import replace

import pytest
from lxml import etree
from rdflib import XSD, Literal, URIRef

from semquill.domain.annotation import Annotation, AnnotationError, AnnotationSet, Target
from semquill.domain.mapping import MappingError, MappingRule, PropertyRule, SemanticMapping, SubjectRule
from semquill.domain.profile import AttributeSpec, ProfileError, ProfileRule, Semantics, TEIProfile
from semquill.domain.source import Block, BlockType, SourceDocument
from semquill.importers.txt import import_txt
from semquill.mapping.serialization import mapping_from_dict, mapping_to_dict
from semquill.profiles.capabilities import (SEMANTIC_CATALOGUE, VALUES_CATALOGUE, check_profile,
                                            catalogue_for_schema, preview)
from semquill.profiles.loader import BUILTIN_DIR, load_profile, profile_to_dict
from semquill.project.persistence import (PersistenceError, format_version, open_project,
                                          save_project)
from semquill.project.project import Project
from semquill.project.workflow import tei_conservation
from semquill.tei.document import XML_ID, documentary_text, regularised_form, tei
from semquill.tei.reader import read_records

VALUES = BUILTIN_DIR / "values" / "tei_values.rng"
SEMANTIC = BUILTIN_DIR / "basic" / "tei_semantic.rng"
TEXT = "Taresa Díaz, oriz, por quaraenta e tres maravedís."
EX = "http://example.org/"


def _rs(type_: str, semantics: Semantics, extra=()) -> ProfileRule:
    return ProfileRule(type_, type_, "rs", type_.title(),
                       (AttributeSpec("type", fixed=type_), AttributeSpec("ref"), *extra),
                       semantics=semantics)


def make_profile(schema=VALUES, contract=4, regularised=True) -> TEIProfile:
    return TEIProfile("values-test", "1", schema, (
        ProfileRule("person", "person", "persName", "Person", (AttributeSpec("ref"),),
                    semantics=Semantics("entity", identity="ref", regularised=regularised)),
        _rs("given-name", Semantics("property", owner="ref", regularised=regularised)),
        _rs("occupation", Semantics("entity", identity="ref", regularised=regularised)),
        _rs("price", Semantics("entity", identity="ref")),
        ProfileRule("number", "number", "num", "Number",
                    (AttributeSpec("value", datatype="integer"),),
                    semantics=Semantics("markup")),
    ), label="Values test", contract=contract)


def make_source(directory=None) -> SourceDocument:
    if directory is not None:  # a real file, for persistence
        path = directory / "doc.txt"
        path.write_text(TEXT, encoding="utf-8")
        source = import_txt(path)
        assert source.blocks[0].id == "b1" and source.blocks[0].text == TEXT
        return source
    return SourceDocument("doc", "doc.txt", "text/plain", "txt", "1", "sha256:x",
                          (Block("b1", BlockType.PARAGRAPH, TEXT, 0),))


def span(text: str, start: int = 0) -> Target:
    i = TEXT.index(text, start)
    return Target("b1", i, i + len(text))


def make_project(directory=None, **kw) -> Project:
    project = Project(make_source(directory), make_profile(**kw))
    project.annotate(span("Taresa Díaz"), "person", {"ref": "#P1"})
    project.annotate(span("Taresa"), "given-name", {"ref": "#P1"}, regularised="Teresa")
    project.annotate(span("oriz"), "occupation", {"ref": "#Oc1"}, regularised="Oriz")
    project.annotate(span("quaraenta e tres maravedís"), "price", {"ref": "#Pay"})
    project.annotate(span("quaraenta e tres"), "number", {"value": "43"})
    return project


MAPPING = {
    "id": "values-test", "version": "1", "base": EX,
    "namespaces": {"ex": EX, "xsd": str(XSD)},
    "rules": [
        {"id": "person", "element": "persName", "subject": {"source": "attribute", "attribute": "ref"},
         "types": ["ex:Person"], "properties": [
             {"predicate": "ex:written", "source": "text"},
             {"predicate": "ex:name", "source": "regularised", "fallback": "text"}]},
        {"id": "given", "element": "rs", "match": {"attribute": "type", "equals": "given-name"},
         "subject": {"source": "attribute", "attribute": "ref"}, "properties": [
             {"predicate": "ex:givenName", "source": "regularised", "fallback": "text"}]},
        {"id": "occupation", "element": "rs", "match": {"attribute": "type", "equals": "occupation"},
         "subject": {"source": "attribute", "attribute": "ref"}, "types": ["ex:Occupation"],
         "properties": [{"predicate": "ex:label", "source": "text"},
                        {"predicate": "ex:label", "source": "regularised"}]},
        {"id": "price", "element": "rs", "match": {"attribute": "type", "equals": "price"},
         "subject": {"source": "attribute", "attribute": "ref"}, "types": ["ex:Amount"],
         "properties": [{"predicate": "ex:value", "source": "attribute", "attribute": "value",
                         "contained": "num", "datatype": "xsd:integer"}]},
    ],
}


# --- profile contract and catalogue -------------------------------------------------
def test_regularised_needs_contract_4_and_an_entity_or_property_type():
    with pytest.raises(ProfileError, match="contract 4"):
        make_profile(contract=3)
    with pytest.raises(ProfileError, match="only entity and property"):
        Semantics("markup", regularised=True)


def test_profile_with_regularised_types_passes_every_check_on_the_values_schema():
    assert catalogue_for_schema(VALUES) is VALUES_CATALOGUE
    assert check_profile(make_profile()) == []


def test_the_semantic_schema_does_not_allow_a_regularised_form():
    issues = check_profile(make_profile(schema=SEMANTIC))
    assert {i.check for i in issues} == {"schema"}
    assert any("regularised form" in i.message for i in issues)
    assert not SEMANTIC_CATALOGUE.element("rs").regularisation


def test_preview_validates_the_choice_construction_against_the_schema():
    profile = make_profile()
    p = preview(profile, profile.rule("given-name"))
    assert p.conforms, p.messages
    assert "<choice><orig>Example passage</orig><reg>Example form</reg></choice>" in p.fragment


def test_loader_round_trip_keeps_regularised(tmp_path):
    profile = make_profile()
    data = profile_to_dict(profile, "tei_values.rng")
    rule = next(r for r in data["rules"] if r["id"] == "given-name")
    assert rule["semantics"]["regularised"] is True
    (tmp_path / "tei_values.rng").write_bytes(VALUES.read_bytes())
    (tmp_path / "profile.json").write_text(json.dumps(data), encoding="utf-8")
    assert load_profile(tmp_path / "profile.json") == replace(profile,
                                                             schema_path=tmp_path / "tei_values.rng")


# --- annotations ------------------------------------------------------------------------
def test_only_types_that_allow_it_carry_a_regularised_form():
    annotations = AnnotationSet(make_source(), make_profile())
    with pytest.raises(AnnotationError, match="cannot carry a regularised form"):
        annotations.add(Annotation("a", span("quaraenta e tres maravedís"), "price",
                                   {"ref": "#Pay"}, regularised="43 maravedís"))
    for bad in ("", " Oriz", "Oriz "):
        with pytest.raises(AnnotationError, match="regularised form"):
            annotations.add(Annotation("b", span("oriz"), "occupation", {"ref": "#O"},
                                       regularised=bad))


def test_numeric_value_is_checked_against_the_profile_datatype():
    annotations = AnnotationSet(make_source(), make_profile())
    with pytest.raises(AnnotationError, match="not a valid integer"):
        annotations.add(Annotation("n", span("quaraenta e tres"), "number",
                                   {"value": "quaraenta"}))


# --- TEI --------------------------------------------------------------------------------
def test_tei_keeps_the_passage_as_written_and_adds_the_regularised_form():
    project = make_project()
    tei_doc = project.generate_tei()
    assert project.validate_tei().conforms
    paragraph = tei_doc.node("b1")
    assert documentary_text(paragraph) == TEXT  # the transcription is unaltered
    given = next(e for e in paragraph.iter(tei("rs")) if e.get("type") == "given-name")
    assert etree.tostring(given, encoding="unicode", with_tail=False).endswith(
        "<choice><orig>Taresa</orig><reg>Teresa</reg></choice></rs>")
    person = next(paragraph.iter(tei("persName")))
    assert regularised_form(person) is None  # the nested form belongs to the given name
    assert documentary_text(person) == "Taresa Díaz"
    num = next(paragraph.iter(tei("num")))
    assert (num.get("value"), num.text) == ("43", "quaraenta e tres")


def test_reader_recovers_regularised_forms_and_conservation_checks_them():
    project = make_project()
    tei_doc = project.generate_tei()
    records = {r.type: r for r in read_records(tei_doc, project.profile)}
    assert (records["given-name"].text, records["given-name"].regularised) == ("Taresa", "Teresa")
    assert records["person"].text == "Taresa Díaz" and records["person"].regularised is None
    result = tei_conservation(project, tei_doc)
    assert result.conserved and result.counts["regularised"] == 2
    reg = next(tei_doc.root.iter(tei("reg")))
    reg.text = "Taresa"  # a lost regularisation is reported
    result = tei_conservation(project, tei_doc)
    assert not result.conserved
    assert any("regularised" in m for m in result.missing)


def test_crossing_passage_keeps_its_regularised_form_in_the_stand_off_copy():
    profile = make_profile()
    project = Project(make_source(), profile)
    project.annotate(span("Taresa Díaz"), "person", {"ref": "#P1"})
    project.annotate(span("Díaz, oriz"), "occupation", {"ref": "#Oc1"}, regularised="X")
    tei_doc = project.generate_tei()
    assert project.validate_tei().conforms
    assert tei_conservation(project, tei_doc).conserved
    copy = tei_doc.root.find(f".//{tei('back')}//{tei('rs')}")
    assert regularised_form(copy) == "X" and documentary_text(copy) == "Díaz, oriz"


# --- persistence --------------------------------------------------------------------------
def test_format_3_is_written_only_with_regularised_forms(tmp_path):
    project = make_project(tmp_path)
    assert format_version(project) == 3
    save_project(project, tmp_path / "p")
    reopened = open_project(tmp_path / "p")
    assert ({a.id: a.regularised for a in reopened.annotations}
            == {a.id: a.regularised for a in project.annotations})
    plain = Project(make_source(tmp_path), make_profile())
    plain.annotate(span("oriz"), "occupation", {"ref": "#Oc1"})
    assert format_version(plain) == 1


def test_a_version_2_file_with_a_regularised_form_is_refused(tmp_path):
    save_project(make_project(tmp_path), tmp_path / "p")
    meta = json.loads((tmp_path / "p" / "project.json").read_text(encoding="utf-8"))
    meta["project_format_version"] = 2
    (tmp_path / "p" / "project.json").write_text(json.dumps(meta), encoding="utf-8")
    with pytest.raises(PersistenceError, match="regularised|expected keys"):
        open_project(tmp_path / "p")


# --- mapping model ------------------------------------------------------------------------
def test_mapping_round_trip_and_invalid_combinations():
    mapping = mapping_from_dict(MAPPING)
    assert mapping_from_dict(mapping_to_dict(mapping)) == mapping
    with pytest.raises(MappingError, match="fallback"):
        PropertyRule("ex:p", "text", fallback="text")
    with pytest.raises(MappingError, match="fallback"):
        PropertyRule("ex:p", "regularised", fallback="attribute")
    with pytest.raises(MappingError, match="contained"):
        PropertyRule("ex:p", "regularised", contained="num")
    with pytest.raises(MappingError, match="contained"):
        PropertyRule("ex:p", "attribute", attribute="value", contained="a/b")
    with pytest.raises(MappingError, match="attribute"):
        PropertyRule("ex:p", "regularised", attribute="key")


def test_attribute_uses_report_values_read_from_a_contained_element():
    mapping = mapping_from_dict(MAPPING)
    uses = mapping.attribute_uses("num", "value")
    assert [(u.rule_id, u.predicate, u.datatype) for u in uses] == [
        ("price", "ex:value", "xsd:integer")]
    assert mapping.attribute_uses("rs", "value") == ()


# --- RDF ----------------------------------------------------------------------------------
def test_rdf_states_written_and_regularised_forms_as_configured():
    project = make_project()
    project.set_mapping(mapping_from_dict(MAPPING))
    project.generate_tei()
    project.generate_rdf()
    g = project.rdf
    ex = lambda local: URIRef(EX + local)  # noqa: E731
    assert set(g.objects(ex("Oc1"), ex("label"))) == {Literal("oriz"), Literal("Oriz")}
    # the regularised form replaces the written one only where the mapping says so
    assert set(g.objects(ex("P1"), ex("givenName"))) == {Literal("Teresa")}
    # text is the passage as written; without a form of its own, fallback gives the text
    assert set(g.objects(ex("P1"), ex("written"))) == {Literal("Taresa Díaz")}
    assert set(g.objects(ex("P1"), ex("name"))) == {Literal("Taresa Díaz")}
    assert set(g.objects(ex("Pay"), ex("value"))) == {Literal("43", datatype=XSD.integer)}


def test_without_a_regularised_form_nothing_or_the_text_is_stated():
    project = Project(make_source(), make_profile())
    project.annotate(span("oriz"), "occupation", {"ref": "#Oc1"})
    project.annotate(span("Taresa"), "given-name", {"ref": "#P1"})
    project.set_mapping(mapping_from_dict(MAPPING))
    project.generate_tei()
    project.generate_rdf()
    g = project.rdf
    assert set(g.objects(URIRef(EX + "Oc1"), URIRef(EX + "label"))) == {Literal("oriz")}
    assert set(g.objects(URIRef(EX + "P1"), URIRef(EX + "givenName"))) == {Literal("Taresa")}


def test_contained_value_is_traced_to_the_number_annotation_and_its_passage():
    project = make_project()
    project.set_mapping(mapping_from_dict(MAPPING))
    tei_doc = project.generate_tei()
    project.generate_rdf()
    triple = (URIRef(EX + "Pay"), URIRef(EX + "value"), Literal("43", datatype=XSD.integer))
    (record,) = project.provenance.for_triple(triple)
    number = next(a for a in project.annotations if a.type == "number")
    assert record.mapping_rule_id == "price"
    assert record.annotation_id == number.id == record.tei_node_id
    assert record.source_target == number.target
    assert TEXT[number.target.start:number.target.end] == "quaraenta e tres"
    assert tei_doc.node(record.tei_node_id).get("value") == "43"


def test_regularised_triple_is_traced_to_its_annotation():
    project = make_project()
    project.set_mapping(mapping_from_dict(MAPPING))
    project.generate_tei()
    project.generate_rdf()
    triple = (URIRef(EX + "Oc1"), URIRef(EX + "label"), Literal("Oriz"))
    (record,) = project.provenance.for_triple(triple)
    occupation = next(a for a in project.annotations if a.type == "occupation")
    assert record.annotation_id == occupation.id and record.source_target == occupation.target


def test_a_profile_that_no_longer_allows_the_form_cannot_replace_the_active_one():
    project = make_project()
    without = make_profile(regularised=False)
    problems = project.profile_conflicts(without)
    assert any("would no longer allow its regularised form “Teresa”" in p for p in problems)
    with pytest.raises(ProfileError):
        project.set_profile(without)


# --- semantic workspace services ------------------------------------------------------------
def test_entity_values_offer_the_regularised_form_held_by_one_mention():
    from semquill.project import semantic as sem
    project = make_project()
    occupation = next(e for e in sem.model(project).entities if e.annotation_type == "occupation")
    (value,) = [v for v in sem.entity_values(project, occupation.key)
                if v.attribute == sem.REGULARISED]
    assert (value.label, value.value, value.evidence) == ("Regularised form", "Oriz", "oriz")
    sem.set_entity_value(project, occupation.key, sem.REGULARISED, "Oriz2")
    assert project.annotation(value.holder).regularised == "Oriz2"
    sem.set_entity_value(project, occupation.key, sem.REGULARISED, "")
    assert project.annotation(value.holder).regularised is None
    price = next(e for e in sem.model(project).entities if e.annotation_type == "price")
    assert all(v.attribute != sem.REGULARISED for v in sem.entity_values(project, price.key))
    with pytest.raises(sem.WorkflowError):
        sem.set_entity_value(project, price.key, sem.REGULARISED, "x")


def test_properties_take_a_regularised_form_only_where_the_profile_allows_it():
    from semquill.project import semantic as sem
    project = Project(make_source(), make_profile())
    project.annotate(span("Taresa Díaz"), "person", {"ref": "#P1"})
    person = next(e for e in sem.model(project).entities if e.annotation_type == "person")
    given = sem.add_property(project, person.key, "given-name", span("Taresa"),
                             regularised=" Teresa ")
    assert given.regularised == "Teresa"
    assert sem.set_regularised_form(project, given.id, "").regularised is None
    number = project.annotate(span("quaraenta e tres"), "number", {"value": "43"})
    with pytest.raises(sem.WorkflowError, match="keeps no regularised form"):
        sem.set_regularised_form(project, number.id, "43")
