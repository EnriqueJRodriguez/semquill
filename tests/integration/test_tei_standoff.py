"""Entities without mention and crossing passages: TEI, validity, conservation,
RDF, persistence (format v2) and profile restoration.

Validity (Relax NG), conservation (reading the TEI back) and RDF are checked
separately: a valid TEI could still lose an annotation, which must be reported.
"""

import json
import shutil

import pytest
from lxml import etree
from rdflib import RDF, Literal, Namespace

from semquill.domain.annotation import Target
from semquill.domain.mapping import (
    MappingRule,
    PropertyRule,
    SemanticMapping,
    SubjectRule,
)
from semquill.importers.txt import import_txt
from semquill.profiles.loader import builtin_profile
from semquill.project import semantic as sem
from semquill.project import workflow as wf
from semquill.project.persistence import (
    MissingProfileError,
    PersistenceError,
    open_project,
    save_project,
)
from semquill.project.project import Project
from semquill.tei.document import TEI_NS, XML_ID, TEIDocument
from semquill.validation.relaxng import validate_tei

TEXT = ("Maria Ruiz, vecina de Toledo, vendió una viña a Juan Pérez.\n\n"
        "Después Maria pagó la compensación.\n")
EX = Namespace("http://example.org/")
T = "{%s}" % TEI_NS


@pytest.fixture
def project(tmp_path):
    path = tmp_path / "letter.txt"
    path.write_text(TEXT, encoding="utf-8", newline="\n")
    return Project(import_txt(path), builtin_profile("basic"))


def span(p, text, block=0):
    b = p.source.blocks[block]
    start = b.text.index(text)
    return Target(b.id, start, start + len(text))


def build(p):
    maria = sem.create_entity(p, span(p, "Maria Ruiz"), "person")
    toledo = sem.create_entity(p, span(p, "Toledo"), "place")
    sem.add_mention(p, maria.key, span(p, "Maria", 1))
    event = sem.create_entity_without_mention(p, "event", "Compensation")
    sem.create_relation(p, maria.key, "lives-in", toledo.key)
    sem.create_relation(p, maria.key, "participates-in", event.key,
                        span(p, "Maria pagó la compensación", 1))
    # two passages that cross (not nestable): the model keeps both
    a = p.annotate(span(p, "vendió una viña"), "event", {"ref": "#sale"})
    b = p.annotate(span(p, "una viña a Juan"), "name", {"ref": maria.identity})
    return maria, toledo, event, a, b


def mapping():
    return SemanticMapping(
        id="m", version="1", namespaces={"ex": str(EX)}, base=str(EX),
        rules=(
            MappingRule("person", "persName", SubjectRule("attribute", "ref"), ("ex:Person",)),
            MappingRule("place", "placeName", SubjectRule("attribute", "ref"), ("ex:Place",)),
            MappingRule("event", "rs", SubjectRule("attribute", "ref"), ("ex:Event",),
                        (PropertyRule("ex:label", "text"),),
                        match=_match("event")),
            MappingRule("name", "rs", SubjectRule("attribute", "ref"), (),
                        (PropertyRule("ex:name", "text"),), match=_match("name")),
            MappingRule("participates", "rs", SubjectRule("attribute", "ref"), (),
                        (PropertyRule("ex:participatesIn", "reference", "corresp", term="iri"),),
                        match=_match("participates-in")),
        ))


def _match(value):
    from semquill.domain.mapping import AttributeMatch
    return AttributeMatch("type", value)


def test_register_and_crossing_passages_are_valid_and_conserved(project):
    maria, toledo, event, a, b = build(project)
    assert project.crossing() == [tuple(sorted((a.id, b.id)))]
    tei = project.generate_tei()
    root = etree.fromstring(tei.to_bytes())
    body = root.find(f".//{T}body")
    # the body reproduces the source exactly
    assert [("".join(p.itertext())) for p in body.iter(f"{T}p")] == [
        b_.text for b_ in project.source.blocks]
    register = root.find(f".//{T}back/{T}div[@type='entities']")
    (entry,) = register.iter(f"{T}rs")
    assert entry.get(XML_ID) == event.record and entry.text == "Compensation"
    assert entry.get("type") == "event" and entry.get("ref") == "#event-1"
    assert tei.record_for_xml_id(event.record) == event.record
    assert tei.source_target_for_xml_id(event.record) is None  # no invented passage
    assert tei.overlapping == (b.id,)
    report = project.validate_tei()
    assert report.conforms, [r.message for r in report.results]
    conservation = wf.tei_conservation(project, tei)
    assert conservation.conserved, conservation.missing + conservation.unexpected
    assert conservation.counts["register"] == 1


def test_a_valid_tei_without_the_crossing_passage_is_reported_not_conserving(project):
    *_, a, b = build(project)
    tei = project.generate_tei()
    root = etree.fromstring(tei.to_bytes())
    overlapping = root.find(f".//{T}back/{T}div[@type='overlapping']")
    overlapping.getparent().remove(overlapping)
    for anchor in list(root.iter(f"{T}anchor")):
        parent = anchor.getparent()
        if anchor.tail:
            prev = anchor.getprevious()
            if prev is not None:
                prev.tail = (prev.tail or "") + anchor.tail
            else:
                parent.text = (parent.text or "") + anchor.tail
        parent.remove(anchor)
    tampered = TEIDocument(etree.ElementTree(root), tei.annotation_to_xml_id,
                           tei.block_to_xml_id, tei.annotation_targets)
    assert validate_tei(tampered, project.profile.schema_path).conforms  # still valid…
    result = wf.tei_conservation(project, tampered)
    assert not result.conserved  # …but the annotation is lost, and this is reported
    assert any(b.id in m for m in result.missing)


def test_a_copy_that_differs_from_the_anchored_passage_is_detected(project):
    *_, a, b = build(project)
    tei = project.generate_tei()
    root = etree.fromstring(tei.to_bytes())
    copy = root.find(f".//{T}back/{T}div[@type='overlapping']//{T}rs")
    copy.text = "something else"
    tampered = TEIDocument(etree.ElementTree(root), tei.annotation_to_xml_id,
                           tei.block_to_xml_id, tei.annotation_targets)
    assert not wf.tei_conservation(project, tampered).conserved


def test_rdf_includes_entities_without_mention_and_crossing_annotations(project):
    maria, toledo, event, a, b = build(project)
    project.set_mapping(mapping())
    project.generate_tei()
    result = project.generate_rdf()
    g = result.graph
    assert (EX["event-1"], RDF.type, EX.Event) in g
    assert (EX["event-1"], EX.label, Literal("Compensation")) in g  # the visible name
    assert (EX["person-1"], EX.participatesIn, EX["event-1"]) in g
    assert (EX["person-1"], EX.name, Literal("una viña a Juan")) in g  # crossing passage
    # provenance: the register entry has no passage; the crossing one keeps its span
    (record,) = result.provenance.for_triple((EX["event-1"], RDF.type, EX.Event))
    assert record.tei_node_id == event.record and record.source_target is None
    (crossing,) = result.provenance.for_triple(
        (EX["person-1"], EX.name, Literal("una viña a Juan")))
    assert crossing.annotation_id == b.id and crossing.source_target == b.target
    origins = sem.triple_origins(project, (EX["event-1"], RDF.type, EX.Event))
    assert origins[0].evidence is None and "without mention" in origins[0].statement


def test_no_back_without_register_or_crossing(project):
    sem.create_entity(project, span(project, "Maria Ruiz"), "person")
    root = etree.fromstring(project.generate_tei().to_bytes())
    assert root.find(f".//{T}back") is None and next(root.iter(f"{T}anchor"), None) is None


def test_format_v2_round_trip_and_v1_when_nothing_new(project, tmp_path):
    sem.create_entity(project, span(project, "Maria Ruiz"), "person")
    save_project(project, tmp_path / "v1")
    assert json.loads((tmp_path / "v1" / "project.json").read_text())[
        "project_format_version"] == 1
    assert "entities" not in json.loads((tmp_path / "v1" / "annotations.json").read_text())
    p = Project(project.source, project.profile)
    maria, toledo, event, a, b = build(p)
    save_project(p, tmp_path / "v2")
    meta = json.loads((tmp_path / "v2" / "project.json").read_text())
    assert meta["project_format_version"] == 2
    reopened = open_project(tmp_path / "v2")
    assert reopened.records == p.records
    assert {x.id: x for x in reopened.annotations} == {x.id: x for x in p.annotations}
    assert reopened.crossing() == p.crossing()
    entities = sem.model(reopened).entities
    assert [(e.label, e.has_mention, len(e.mentions)) for e in entities] == [
        ("Maria Ruiz", True, 2), ("Toledo", True, 1), ("vendió una viña", True, 1),
        ("Compensation", False, 0)]


def test_a_v1_project_with_register_entries_is_refused(project, tmp_path):
    p = Project(project.source, project.profile)
    sem.create_entity_without_mention(p, "event", "Sale")
    save_project(p, tmp_path / "x")
    meta = json.loads((tmp_path / "x" / "project.json").read_text())
    meta["project_format_version"] = 1
    (tmp_path / "x" / "project.json").write_text(json.dumps(meta))
    with pytest.raises(PersistenceError, match="unexpected key"):
        open_project(tmp_path / "x")


def test_missing_profile_is_named_and_only_the_same_profile_may_supply_it(project, tmp_path):
    sem.create_entity(project, span(project, "Maria Ruiz"), "person")
    save_project(project, tmp_path / "p")
    shutil.rmtree(tmp_path / "p" / "profile")
    with pytest.raises(MissingProfileError) as caught:
        open_project(tmp_path / "p")
    assert (caught.value.profile_id, caught.value.version) == ("basic-semantic", "1")
    assert "basic-semantic" in str(caught.value)
    reopened = open_project(tmp_path / "p", builtin_profile("basic"))
    assert reopened.profile.id == "basic-semantic" and len(reopened.annotations) == 1
    with pytest.raises(PersistenceError, match="does not match"):
        open_project(tmp_path / "p", builtin_profile())  # never another profile
