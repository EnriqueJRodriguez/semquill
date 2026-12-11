"""Semantic operations in the researcher's terms (core, no Qt, no mapping).

Entities from a passage or without mention (entity register), repeated mentions,
visible names, deletion with dependencies, properties with typed and normalised
values, relations with restrictions and evidence, search, contract 2 profiles.
"""

import pytest

from semquill.domain.annotation import (
    AnnotationError,
    EntityRecord,
    EntityRegister,
    Target,
)
from semquill.domain.profile import ProfileError
from semquill.domain.source import Block, BlockType, SourceDocument
from semquill.profiles.capabilities import check_profile, supports_standoff
from semquill.profiles.loader import builtin_profile, profile_from_dict, profile_to_dict
from semquill.project import semantic as sem
from semquill.project import workflow as wf
from semquill.project.project import Project
from semquill.project.workflow import WorkflowError

TEXT = ("Maria Ruiz, vecina de Toledo, vendió una viña a Juan Pérez el 12 de marzo de 1250. "
        "Después Maria pagó la compensación.")


@pytest.fixture
def basic():
    return builtin_profile("basic")


@pytest.fixture
def project(basic):
    source = SourceDocument("d", "d.txt", "text/plain", "txt", "1", "sha256:x",
                            (Block("b1", BlockType.PARAGRAPH, TEXT, 0),))
    return Project(source, basic)


def span(p, text, occurrence=0):
    block = p.source.blocks[0]
    start = -1
    for _ in range(occurrence + 1):
        start = block.text.index(text, start + 1)
    return Target(block.id, start, start + len(text))


# --- the basic semantic profile -------------------------------------------------------
def test_basic_profile_is_categorised_contract_2_and_within_the_capability_contract(basic):
    assert basic.categorised and basic.contract == 2
    assert check_profile(basic) == []
    assert supports_standoff(basic.schema_path)
    roles = wf.classify(basic)
    assert {r.annotation_type for r in wf.types_of_kind(roles, wf.ENTITY)} == {
        "person", "place", "organisation", "event"}
    assert [r.annotation_type for r in wf.types_of_kind(roles, wf.ENTITY)
            if r.without_mention] == ["event"]
    assert roles["date"].value_source == "attribute" and roles["date"].datatype == "date"


def test_without_mention_needs_contract_2_and_an_entity(basic):
    data = profile_to_dict(basic, "tei_semantic.rng")
    assert any(r["semantics"].get("without_mention") for r in data["rules"])
    with pytest.raises(ProfileError, match="contract 2"):
        profile_from_dict({**data, "annotation_contract": 1}, basic.schema_path)
    bad = {**data, "rules": [dict(r) for r in data["rules"]]}
    name = next(r for r in bad["rules"] if r["id"] == "name")
    name["semantics"] = {**name["semantics"], "without_mention": True}
    with pytest.raises(ProfileError):
        profile_from_dict(bad, basic.schema_path)
    again = profile_from_dict(data, basic.schema_path)  # lossless round trip
    assert profile_to_dict(again, "tei_semantic.rng") == data


# --- entities ---------------------------------------------------------------------------
def test_create_entity_generates_the_identifier_and_reuses_it_for_new_mentions(project):
    maria = sem.create_entity(project, span(project, "Maria Ruiz"), "person")
    assert maria.identity == "#person-1" and maria.label == "Maria Ruiz"
    again = sem.add_mention(project, maria.key, span(project, "Maria", 1))
    assert again.properties == {"ref": "#person-1"}
    model = sem.model(project)
    assert [len(e.mentions) for e in model.entities] == [2]  # one entity, two mentions
    with pytest.raises(WorkflowError, match="already a mention"):
        sem.add_mention(project, maria.key, span(project, "Maria", 1))
    juan = sem.create_entity(project, span(project, "Juan Pérez"), "person")
    assert juan.identity == "#person-2"


def test_entity_without_mention_only_for_types_the_profile_allows(project):
    with pytest.raises(WorkflowError, match="does not allow a Person without a mention"):
        sem.create_entity_without_mention(project, "person", "Someone")
    with pytest.raises(WorkflowError, match="visible name"):
        sem.create_entity_without_mention(project, "event", "  ")
    event = sem.create_entity_without_mention(project, "event", "Compensation")
    assert not event.has_mention and event.mentions == ()
    assert event.identity == "#event-1" and event.anchor == event.record
    assert project.annotations == ()  # no passage was invented
    (record,) = project.records
    assert (record.type, record.label, dict(record.properties)) == (
        "event", "Compensation", {"ref": "#event-1"})


def test_visible_name_is_a_label_and_can_be_cleared(project):
    # a visible name is a project label of the entity, not a
    # register entry, so it creates no second entity and is never exported.
    maria = sem.create_entity(project, span(project, "Maria Ruiz"), "person",
                              name="María Ruiz (seller)")
    assert maria.label == "María Ruiz (seller)" and maria.record is None
    assert project.records == () and project.labels == {"#person-1": "María Ruiz (seller)"}
    assert project.annotation(maria.mentions[0]).annotated_text(project.source) == "Maria Ruiz"
    renamed = sem.set_visible_name(project, maria.key, "Maria Ruiz")
    assert renamed.label == "Maria Ruiz" and project.labels == {} and project.records == ()
    event = sem.create_entity_without_mention(project, "event", "Sale")
    with pytest.raises(WorkflowError, match="needs a visible name"):
        sem.set_visible_name(project, event.key, "")


def test_delete_entity_checks_dependencies(project):
    maria = sem.create_entity(project, span(project, "Maria Ruiz"), "person")
    toledo = sem.create_entity(project, span(project, "Toledo"), "place")
    sem.add_property(project, maria.key, "name", span(project, "Ruiz"))
    sem.create_relation(project, maria.key, "lives-in", toledo.key)
    plan = sem.plan_delete(project, toledo.key)
    assert len(plan.dependents) == 1 and "Lives in" in plan.summary()
    before = project.annotations
    with pytest.raises(WorkflowError, match="depend on it"):
        sem.delete_entity(project, toledo.key)
    assert project.annotations == before  # refused: nothing changed
    sem.delete_entity(project, maria.key, with_dependents=True)
    assert [a.type for a in project.annotations] == ["place"]


def test_rename_identifier_rewrites_register_entries_too(project):
    event = sem.create_entity_without_mention(project, "event", "Sale")
    maria = sem.create_entity(project, span(project, "Maria Ruiz"), "person")
    sem.create_relation(project, maria.key, "participates-in", event.key,
                        span(project, "vendió una viña"))
    plan = wf.rename_entity(project, "#event-1", "#sale-1250")
    assert plan.register == (event.record,)
    assert project.record(event.record).properties["ref"] == "#sale-1250"
    model = sem.model(project)
    roles = model.roles
    assert wf.check_integrity(project.annotations, project.source, roles,
                              project.records) == []


def test_search_and_disambiguation(project):
    sem.create_entity(project, span(project, "Maria Ruiz"), "person")
    sem.create_entity(project, span(project, "Maria", 1), "person")
    sem.create_entity(project, span(project, "Toledo"), "place")
    entities = sem.model(project).entities
    assert [e.label for e in sem.search(entities, "mar")] == ["Maria Ruiz", "Maria"]
    assert [e.label for e in sem.search(entities, "", "place")] == ["Toledo"]
    assert [e.label for e in sem.search(entities, "#person-2")] == ["Maria"]
    labels = sem.disambiguated(entities)
    assert labels["#place-1"] == "Toledo · Place"
    # identifiers are shown only when names repeat
    sem.create_entity(project, span(project, "Toledo"), "place")
    labels = sem.disambiguated(sem.model(project).entities)
    assert labels["#place-1"] == "Toledo · Place (#place-1)"


# --- properties ---------------------------------------------------------------------------
def test_property_types_follow_the_owner(project):
    maria = sem.create_entity(project, span(project, "Maria Ruiz"), "person")
    toledo = sem.create_entity(project, span(project, "Toledo"), "place")
    m = sem.model(project)
    assert {r.annotation_type for r in sem.property_types(m, m.entity(maria.key))} == {
        "name", "occupation", "date"}
    assert {r.annotation_type for r in sem.property_types(m, m.entity(toledo.key))} == {"name"}
    with pytest.raises(WorkflowError, match="accepts only"):
        sem.add_property(project, toledo.key, "occupation", span(project, "vecina"))
    assert len(project.annotations) == 2


def test_owner_candidates_from_the_selection(project):
    maria = sem.create_entity(project, span(project, "Maria Ruiz"), "person")
    assert [e.key for e in sem.owner_candidates(project, span(project, "Ruiz"))] == [maria.key]
    assert sem.owner_candidates(project, span(project, "Toledo")) == []


def test_normalised_value_is_kept_apart_from_the_passage_and_typed(project):
    event = sem.create_entity_without_mention(project, "event", "Sale")
    when = span(project, "12 de marzo de 1250")
    with pytest.raises(WorkflowError, match="not a valid date"):
        sem.add_property(project, event.key, "date", when, "12/03/1250")
    assert project.annotations == ()
    date = sem.add_property(project, event.key, "date", when, "1250-03-12")
    assert date.properties == {"ref": "#event-1", "when": "1250-03-12"}
    assert date.annotated_text(project.source) == "12 de marzo de 1250"
    with pytest.raises(WorkflowError, match="keeps no normalised value"):
        sem.add_property(project, event.key, "name", span(project, "viña"), "x")
    updated = sem.set_normalised_value(project, date.id, "1250")
    assert updated.properties["when"] == "1250"


# --- relations ----------------------------------------------------------------------------
def test_relation_types_and_objects_follow_the_profile(project):
    maria = sem.create_entity(project, span(project, "Maria Ruiz"), "person")
    toledo = sem.create_entity(project, span(project, "Toledo"), "place")
    m = sem.model(project)
    person, place = m.entity(maria.key), m.entity(toledo.key)
    assert [r.annotation_type for r in sem.relation_types(m, person, place)] == [
        "lives-in", "related-to"]
    assert [r.annotation_type for r in sem.relation_types(m, place, person)] == ["related-to"]
    lives = m.roles["lives-in"]
    assert [e.key for e in sem.object_candidates(m, lives, person)] == [toledo.key]


def test_relation_evidence_is_the_passage_mentioning_both_or_must_be_selected(project):
    maria = sem.create_entity(project, span(project, "Maria Ruiz"), "person")
    toledo = sem.create_entity(project, span(project, "Toledo"), "place")
    relation = sem.create_relation(project, maria.key, "lives-in", toledo.key)
    assert relation.annotated_text(project.source) == "Maria Ruiz, vecina de Toledo"
    assert relation.properties == {"ref": "#person-1",
                                   "corresp": f"#{toledo.mentions[0]}"}
    event = sem.create_entity_without_mention(project, "event", "Compensation")
    with pytest.raises(WorkflowError, match="select in the text the passage"):
        sem.create_relation(project, maria.key, "participates-in", event.key)
    relation = sem.create_relation(project, maria.key, "participates-in", event.key,
                                   span(project, "Maria pagó la compensación"))
    assert relation.properties["corresp"] == f"#{event.record}"  # points to the register
    with pytest.raises(WorkflowError, match="cannot link an entity to itself"):
        sem.create_relation(project, maria.key, "related-to", maria.key,
                            span(project, "Maria Ruiz"))


def test_change_relation_keeps_its_evidence(project):
    maria = sem.create_entity(project, span(project, "Maria Ruiz"), "person")
    juan = sem.create_entity(project, span(project, "Juan Pérez"), "person")
    event = sem.create_entity_without_mention(project, "event", "Sale")
    evidence = span(project, "vendió una viña a Juan Pérez")
    relation = sem.create_relation(project, maria.key, "participates-in", event.key, evidence)
    changed = sem.change_relation(project, relation.id, subject_key=juan.key)
    assert changed.properties["ref"] == "#person-2" and changed.target == evidence


def test_assertions_lists_read_in_plain_words(project):
    maria = sem.create_entity(project, span(project, "Maria Ruiz"), "person")
    toledo = sem.create_entity(project, span(project, "Toledo"), "place")
    sem.add_property(project, maria.key, "name", span(project, "Ruiz"))
    sem.create_relation(project, maria.key, "lives-in", toledo.key)
    (prop,) = sem.assertions(project, wf.PROPERTY)
    assert prop.text == "Name: Ruiz → Maria Ruiz" and prop.subject_key == maria.key
    (rel,) = sem.assertions(project, wf.RELATION)
    assert rel.text == "Maria Ruiz → Lives in → Toledo" and not rel.problems


# --- the register domain -------------------------------------------------------------------
def test_register_entries_are_checked_against_the_profile(basic):
    register = EntityRegister(basic)
    with pytest.raises(AnnotationError, match="not an entity type"):
        register.add(EntityRecord("ent-1", "name", "x"))
    with pytest.raises(AnnotationError, match="visible name"):
        register.add(EntityRecord("ent-1", "event", " x "))
    with pytest.raises(AnnotationError, match="valid xml:id"):
        register.add(EntityRecord("1-bad", "event", "x"))
    entry = register.add(EntityRecord("ent-1", "event", "Sale", {"ref": "#e"}))
    assert entry.profile_rule_id == "event"
    with pytest.raises(AnnotationError, match="persistent"):
        register.modify("ent-1", id="ent-2")


def test_register_ids_cannot_collide_with_annotations(project):
    a = project.annotate(span(project, "Toledo"), "place", {"ref": "#p"})
    with pytest.raises(AnnotationError, match="already used"):
        Project(project.source, project.profile, project.annotations,
                records=[EntityRecord(a.id, "event", "x")])


def test_integrity_reports_an_entry_of_a_type_that_needs_a_mention(project):
    record = project._records.add(EntityRecord("ent-x", "person", "Ghost", {"ref": "#g"}))
    issues = wf.check_integrity(project.annotations, project.source,
                                wf.classify(project.profile), project.records)
    assert [(i.annotation_id, i.severity) for i in issues] == [(record.id, wf.ERROR)]
    assert "does not allow" in issues[0].message


def test_tei_export_report_states_what_needs_the_stand_off_lists(project):
    report = sem.tei_export_report(project)
    assert report.representable and not report.needs_standoff
    sem.create_entity_without_mention(project, "event", "Sale")
    a = project.annotate(span(project, "Maria Ruiz, vecina"), "person", {"ref": "#a"})
    b = project.annotate(span(project, "vecina de Toledo"), "place", {"ref": "#b"})
    report = sem.tei_export_report(project)
    assert report.overlapping == (b.id,) and len(report.register) == 1
    assert report.representable  # the bundled semantic schema accepts both
    assert a.id not in report.overlapping
