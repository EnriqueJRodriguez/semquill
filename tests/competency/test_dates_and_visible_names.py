"""Date identity, visible names and the manually entered normalised date.

* Creating a Date from a selection with a different visible name gives ONE entity
  (an earlier version created a second, mention-less Date entry, reported as
  "Annotation model: 1 error").
* Visible names are project labels: renaming never changes TEI or RDF of entities
  with mentions (Person, Place, Date, and Sale/Compensation mentions); for entities
  without mention the name is the register text, which the D93 mapping does not read.
* The normalised date is a value of the Date entity declared by the profile
  (contract 3, ``values: ["when"]``, datatype ``iso-date``), entered by hand,
  validated as a calendar date, never inferred; TEI ``date/@when``; RDF through the
  unchanged D93 mapping (``crm:P82_at_some_time_within``, xsd:date).
"""

import json
from pathlib import Path

import pytest
from rdflib import RDF, Literal, Namespace, URIRef
XSD_DATE = URIRef("http://www.w3.org/2001/XMLSchema#date")

from semquill.domain.annotation import EntityRecord, Target
from semquill.importers.txt import import_txt
from semquill.mapping.serialization import load_mapping
from semquill.profiles.package import read_package
from semquill.project import semantic as sem
from semquill.project import workflow as wf
from semquill.project.persistence import open_project, save_project
from semquill.project.project import Project
from semquill.tei.document import TEI_NS

ROOT = Path(__file__).resolve().parents[2]
MCKG = ROOT / "evaluation" / "reference-materials"
PROFILE = ROOT / "configurations" / "mckg" / "mckg-profile.zip"
MAPPING = ROOT / "evaluation" / "d93" / "initial-project" / "mappings" / "mapping.json"
DATE_TEXT = ("veynte e nueve días de mayo, era de mille e trezientos e ochaenta e seys "
             "annos")
CRM = Namespace("http://www.cidoc-crm.org/cidoc-crm/")
EX = Namespace("http://example.org/")


def span(p, text):
    t = p.source.blocks[0].text
    i = t.index(text)
    return Target(p.source.blocks[0].id, i, i + len(text))


@pytest.fixture
def d93():
    return Project(import_txt(MCKG / "D93.txt"), read_package(PROFILE),
                   mapping=load_mapping(MAPPING))


def rdf(p):
    p.generate_tei()
    return set(p.generate_rdf().graph)


def test_profile_declares_the_normalised_date_as_a_date_value(d93):
    roles = wf.classify(d93.profile)
    assert d93.profile.contract >= 3 and roles["date"].values == ("when",)  # v5: contract 4
    assert d93.profile.rule_for_type("date").attribute("when").datatype == "iso-date"
    assert all(not r.values for t, r in roles.items() if t != "date")  # no other type


def test_creating_a_date_with_a_visible_name_gives_one_entity(d93, tmp_path):
    date = sem.create_entity(d93, span(d93, DATE_TEXT), "date", name="Fecha del documento")
    entities = sem.model(d93).entities
    assert len(entities) == 1 and entities[0].label == "Fecha del documento"
    assert d93.records == () and len(date.mentions) == 1
    assert wf.check_integrity(d93.annotations, d93.source, wf.classify(d93.profile),
                              d93.records) == []  # no "Date without mention" error
    save_project(d93, tmp_path / "p")
    p = open_project(tmp_path / "p")
    (again,) = sem.model(p).entities
    assert (again.key, again.label, again.mentions) == (date.key, "Fecha del documento",
                                                        date.mentions)
    root = p.generate_tei().root
    assert root.find(f".//{{{TEI_NS}}}back") is None  # the name is not exported


def test_normalised_date_entered_edited_cleared_and_validated(d93, tmp_path):
    date = sem.create_entity(d93, span(d93, DATE_TEXT), "date", name="Fecha del documento")
    (value,) = sem.entity_values(d93, date.key)
    assert (value.label, value.value, value.evidence) == ("Normalised date", None, DATE_TEXT)
    for bad in ("1348", "29/05/1348", "1348-02-30", "1348-5-29"):
        with pytest.raises(wf.WorkflowError):
            sem.set_entity_value(d93, date.key, "when", bad)
    assert sem.entity_values(d93, date.key)[0].value is None  # nothing stored
    sem.set_entity_value(d93, date.key, "when", "1348-05-29")
    assert d93.annotation(date.mentions[0]).properties == {"when": "1348-05-29"}
    assert d93.annotation(date.mentions[0]).annotated_text(d93.source) == DATE_TEXT
    assert sem.model(d93).entity(date.key).label == "Fecha del documento"
    save_project(d93, tmp_path / "p")
    p = open_project(tmp_path / "p")
    assert sem.entity_values(p, date.key)[0].value == "1348-05-29"
    tei = p.generate_tei()
    (el,) = tei.root.iter(f"{{{TEI_NS}}}date")
    assert el.get("when") == "1348-05-29" and "".join(el.itertext()) == DATE_TEXT
    assert wf.tei_conservation(p, tei).conserved and p.validate_tei().conforms
    g = set(p.generate_rdf().graph)
    subject = EX[date.mentions[0]]
    assert (subject, RDF.type, CRM["E52_Time-Span"]) in g
    assert (subject, CRM.P82_at_some_time_within,
            Literal("1348-05-29", datatype=XSD_DATE)) in g
    # the same value as D93.ttl gives its time-span (the IRI differs: CAP-6)
    sem.set_entity_value(p, date.key, "when", "1348-05-28")
    assert sem.entity_values(p, date.key)[0].value == "1348-05-28"
    sem.set_entity_value(p, date.key, "when", "")
    assert sem.entity_values(p, date.key)[0].value is None
    assert p.annotation(date.mentions[0]).properties == {}


def test_values_only_where_the_profile_declares_them(d93):
    person = sem.create_entity(d93, span(d93, "Alffonso Ferrándiz"), "person")
    assert sem.entity_values(d93, person.key) == []
    with pytest.raises(wf.WorkflowError, match="declares no value"):
        sem.set_entity_value(d93, person.key, "when", "1348-05-29")


def test_renaming_never_changes_tei_or_rdf_of_entities_with_mentions(d93):
    person = sem.create_entity(d93, span(d93, "Alffonso Ferrándiz"), "person")
    place = sem.create_entity(d93, span(d93, "Fueio"), "place")
    date = sem.create_entity(d93, span(d93, DATE_TEXT), "date")
    sem.set_entity_value(d93, date.key, "when", "1348-05-29")
    sale = sem.create_entity(d93, span(d93, "vendí"), "sale")
    comp = sem.create_entity_without_mention(d93, "compensation", "Compensation")
    sale2 = sem.create_entity_without_mention(d93, "sale", "Another sale")
    tei_before = d93.generate_tei().to_bytes()
    before = rdf(d93)
    for entity, name in ((person, "Alfonso F."), (place, "Fuejo"), (date, "Fecha"),
                         (sale, "La venta")):
        sem.set_visible_name(d93, entity.key, name)
    assert d93.generate_tei().to_bytes() == tei_before  # labels are not exported
    for entity, name in ((comp, "Compensation renamed"), (sale2, "Sale renamed")):
        sem.set_visible_name(d93, entity.key, name)
    after = rdf(d93)
    assert after == before  # the D93 mapping reads no text of events without mention
    assert {e.label for e in sem.model(d93).entities} >= {
        "Alfonso F.", "Fuejo", "Fecha", "La venta", "Compensation renamed", "Sale renamed"}


def test_identifier_rename_keeps_the_visible_name(d93):
    person = sem.create_entity(d93, span(d93, "Alffonso Ferrándiz"), "person",
                               name="Alfonso")
    wf.rename_entity(d93, person.identity, "#D93P157")
    (entity,) = sem.model(d93).entities
    assert entity.key == "#D93P157" and entity.label == "Alfonso"
    assert d93.labels == {"#D93P157": "Alfonso"}


def test_defective_entries_of_earlier_projects_are_repaired_only_explicitly(d93):
    """A project saved by an earlier version: the Date name as a separate entry (orphan), a Person
    name as an entry attached by identifier. Nothing changes on opening; the repair
    plan says what it would do; applying it changes no RDF of the mentions."""
    date = sem.create_entity(d93, span(d93, DATE_TEXT), "date")
    person = sem.create_entity(d93, span(d93, "Alffonso Ferrándiz"), "person")
    d93._records.add(EntityRecord("ent-a", "date", "Fecha del documento", {}))
    d93._records.add(EntityRecord("ent-b", "person", "Alfonso", {"ref": "#person-1"}))
    roles = wf.classify(d93.profile)
    issues = wf.check_integrity(d93.annotations, d93.source, roles, d93.records)
    assert [i.annotation_id for i in issues] == ["ent-a"]
    assert "Repair visible names" in issues[0].message
    plan = sem.plan_label_repair(d93)
    assert [(i.record_id, i.kind, i.entity_key) for i in plan] == [
        ("ent-a", "orphan", date.key), ("ent-b", "label", person.key)]
    assert len(d93.records) == 2  # planning changes nothing
    assert sem.apply_label_repair(d93, plan) == 2
    assert d93.records == () and d93.labels == {date.key: "Fecha del documento",
                                                person.key: "Alfonso"}
    assert len(sem.model(d93).entities) == 2
    assert wf.check_integrity(d93.annotations, d93.source, roles, d93.records) == []


def test_ambiguous_orphan_entries_are_left_for_the_researcher(d93):
    # two Date mentions without a name: which one the entry named cannot be known
    sem.create_entity(d93, span(d93, DATE_TEXT), "date")
    sem.create_entity(d93, span(d93, "veynte e nueve días de mayo"), "date")
    d93._records.add(EntityRecord("ent-a", "date", "Fecha", {}))
    (item,) = sem.plan_label_repair(d93)
    assert item.entity_key is None and "decide by hand" in item.description
    assert sem.apply_label_repair(d93, [item]) == 0 and len(d93.records) == 1
