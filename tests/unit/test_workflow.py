"""Generic annotation model: categories from the profile, identifiers, restrictions.

The profile contract states the kind of a type and the allowed relation objects;
identifiers are generated without a mapping. Stable identifiers, renaming, owner
suggestion, evidence span and RDF preview are also covered.
"""

import pytest

from semquill.domain.annotation import Target
from semquill.domain.profile import ENTITY, MARKUP, PROPERTY, RELATION
from semquill.importers.txt import import_txt
from semquill.mapping.serialization import mapping_from_dict
from semquill.profiles.capabilities import LINKED_CATALOGUE, check_profile
from semquill.profiles.loader import profile_from_dict
from semquill.project.persistence import open_project, save_project
from semquill.project.project import Project
from semquill.project.workflow import (
    NO_MAPPING_MESSAGE,
    UNCLASSIFIED,
    IdentifierPolicy,
    WorkflowError,
    check_identifier,
    check_integrity,
    check_new,
    classify,
    complete_identity,
    describe_relation,
    entities,
    evidence_span,
    identified_choices,
    object_choices,
    overview,
    plan_rename,
    policy_for,
    preview,
    reads_as,
    relation_predicates,
    rename_entity,
    suggest_owner,
    types_of_kind,
)

TEXT = "Alfonso Fernández vende a Juan la viña de Fueio."


def rules(categorised=True):
    ref = {"ref": {}}
    out = [
        {"id": "person", "annotation_type": "person", "label": "Person", "element": "persName",
         "attributes": ref, "semantics": {"category": "entity", "identity": "ref"}},
        {"id": "place", "annotation_type": "place", "label": "Place", "element": "placeName",
         "attributes": ref, "semantics": {"category": "entity", "identity": "ref"}},
        {"id": "family-name", "annotation_type": "family-name", "label": "Family name",
         "element": "rs", "attributes": {"type": {"fixed": "family-name"}, "ref": {}},
         "semantics": {"category": "property", "owner": "ref", "owners": ["person"],
                       "value": {"source": "text"}}},
        {"id": "residence", "annotation_type": "residence", "label": "Residence",
         "element": "rs", "attributes": {"type": {"fixed": "residence"}, "ref": {},
                                         "corresp": {}},
         "semantics": {"category": "relation", "subject": "ref", "object": "corresp",
                       "subjects": ["person"], "objects": ["place"]}},
        {"id": "buyer-of", "annotation_type": "buyer-of", "label": "Buyer of",
         "element": "rs", "attributes": {"type": {"fixed": "buyer-of"}, "ref": {},
                                         "corresp": {}},
         "semantics": {"category": "relation", "subject": "ref", "object": "corresp"}},
        {"id": "note", "annotation_type": "note", "label": "Note", "element": "rs",
         "attributes": {"type": {"fixed": "note"}, "ref": {}},
         "semantics": {"category": "markup"}},
    ]
    if not categorised:
        for r in out:
            del r["semantics"]
    return out


def profile(categorised=True):
    data = {"id": "generic", "version": "1", "label": "Generic", "rules": rules(categorised)}
    if categorised:
        data["annotation_contract"] = 1
    return profile_from_dict(data, LINKED_CATALOGUE.schema_path)


def match(t):
    return {"attribute": "type", "equals": t}


def mapping(inverse=False):
    subj = {"source": "attribute", "attribute": "ref"}
    return mapping_from_dict({
        "id": "m", "version": "1", "base": "http://example.org/",
        "namespaces": {"ex": "http://example.org/"},
        "rules": [
            {"id": "person", "element": "persName", "subject": subj, "types": ["ex:Person"],
             "properties": []},
            {"id": "place", "element": "placeName", "subject": subj, "types": ["ex:Place"],
             "properties": [{"predicate": "ex:label", "source": "text"}]},
            {"id": "family-name", "element": "rs", "match": match("family-name"), "subject": subj,
             "properties": [{"predicate": "ex:familyName", "source": "text"}]},
            {"id": "residence", "element": "rs", "match": match("residence"), "subject": subj,
             "properties": [{"predicate": "ex:residesIn", "source": "reference",
                             "attribute": "corresp", "term": "iri", "targets": ["placeName"]}]},
            {"id": "buyer-of", "element": "rs", "match": match("buyer-of"), "subject": subj,
             "properties": [{"predicate": "ex:buyer", "source": "reference", "inverse": inverse,
                             "attribute": "corresp", "term": "iri"}]},
        ]})


def span(source, text, occurrence=0):
    block = source.blocks[0]
    start = -1
    for _ in range(occurrence + 1):
        start = block.text.index(text, start + 1)
    return Target(block.id, start, start + len(text))


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "t.txt"
    path.write_text(TEXT, encoding="utf-8")
    return import_txt(path)


@pytest.fixture
def project(source):
    """No mapping: the model must work without RDF."""
    return Project(source, profile())


def roles_of(p):
    return classify(p.profile)


def add_entity(p, text, type_, ref=None, occurrence=0):
    props = complete_identity(type_, {"ref": ref} if ref else {}, p.annotations, roles_of(p),
                              policy_for(p.profile))
    return p.annotate(span(p.source, text, occurrence), type_, props)


# --- categories come from the profile only -----------------------------------------
def test_categories_are_declared_by_the_profile_not_the_mapping():
    roles = classify(profile())
    assert {t: r.kind for t, r in roles.items()} == {
        "person": ENTITY, "place": ENTITY, "family-name": PROPERTY, "residence": RELATION,
        "buyer-of": RELATION, "note": MARKUP}
    assert roles["family-name"].identity == "ref" and roles["family-name"].allowed == ("person",)
    assert roles["residence"].pointer == "corresp" and roles["residence"].objects == ("place",)
    # classify takes no mapping: loading one cannot change what a type is
    assert [r.annotation_type for r in types_of_kind(roles, RELATION)] == [
        "residence", "buyer-of"]


def test_legacy_profile_types_are_unclassified_not_guessed():
    roles = classify(profile(categorised=False))
    assert {r.kind for r in roles.values()} == {UNCLASSIFIED}
    # a legacy profile with @ref/@corresp is not read as entities or relations
    assert roles["residence"].pointer is None and roles["person"].identity is None
    assert complete_identity("person", {}, (), roles) == {}


# --- entities and identifiers (no mapping) ----------------------------------------------
def test_generated_identifiers_without_mapping_are_unique_stable_and_not_positional(
        project, tmp_path):
    assert project.mapping is None
    a = add_entity(project, "Alfonso Fernández", "person")
    b = add_entity(project, "Juan", "person")
    c = add_entity(project, "Fueio", "place")
    assert (a.properties["ref"], b.properties["ref"], c.properties["ref"]) == \
        ("#person-1", "#person-2", "#place-1")
    project.modify_annotation(b.id, properties={"ref": "#person-7"})
    assert IdentifierPolicy().new("person", {"#person-1", "#person-7"}) == "#person-8"
    assert IdentifierPolicy("ex:{type}_{n}").new("person", {"ex:person_1"}) == "ex:person_2"
    project.delete_annotation(a.id)
    save_project(project, tmp_path / "p")
    reopened = open_project(tmp_path / "p")
    assert {x.properties["ref"] for x in reopened.annotations} == {"#person-7", "#place-1"}


def test_profile_identifier_template_is_used(source):
    data = {"annotation_contract": 1, "id": "x", "version": "1",
            "identifiers": {"template": "#doc1-{type}{n}"}, "rules": rules()}
    p = Project(source, profile_from_dict(data, LINKED_CATALOGUE.schema_path))
    assert add_entity(p, "Juan", "person").properties["ref"] == "#doc1-person1"


def test_a_mention_linked_to_an_existing_entity(project):
    a = add_entity(project, "Alfonso Fernández", "person", "#D93P157")
    assert a.properties["ref"] == "#D93P157"
    project.annotate(span(project.source, "Alfonso"), "person", {"ref": "#D93P157"})
    people = entities(project.annotations, project.source, roles_of(project))
    assert len(people) == 1 and len(people[0].mentions) == 2
    assert people[0].label == "Alfonso Fernández"


def test_check_identifier_without_and_with_mapping():
    assert check_identifier("#x") is None
    assert check_identifier("http://example.org/x") is None
    assert check_identifier("x") is not None and check_identifier("#a b") is not None
    assert "does not resolve" in check_identifier("nope:x", mapping())


# --- properties --------------------------------------------------------------------
def test_property_owner_is_suggested_only_when_unambiguous_and_allowed(project):
    add_entity(project, "Alfonso Fernández", "person", "#p1")
    add_entity(project, "Fueio", "place", "#fueio")
    roles = roles_of(project)
    ents = entities(project.annotations, project.source, roles)
    allowed = roles["family-name"].allowed
    owner = suggest_owner(span(project.source, "Fernández"), project.annotations, roles, ents,
                          allowed)
    assert owner.identity == "#p1"
    assert suggest_owner(span(project.source, "Juan"), project.annotations, roles, ents,
                         allowed) is None
    # a place is never proposed as owner of a family name
    assert suggest_owner(span(project.source, "Fueio"), project.annotations, roles, ents,
                         allowed) is None
    assert [e.identity for e in identified_choices(roles["family-name"], ents)] == ["#p1"]


def test_nested_property_spans_give_valid_tei_and_rdf(source):
    p = Project(source, profile(), mapping=mapping())
    add_entity(p, "Alfonso Fernández", "person", "#p1")
    prop = p.annotate(span(p.source, "Fernández"), "family-name", {"ref": "#p1"})
    p.generate_tei()
    assert not p.validate_tei().results
    p.generate_rdf()
    triples = {(str(s), str(pr), str(o)) for s, pr, o in p.rdf}
    assert ("http://example.org/p1", "http://example.org/familyName", "Fernández") in triples
    assert prop.id in {r.annotation_id for r in p.provenance.triple_records()}


# --- relations -----------------------------------------------------------------------
def test_relation_objects_and_subjects_respect_the_profile(project):
    add_entity(project, "Alfonso Fernández", "person", "#p1")
    add_entity(project, "Fueio", "place", "#fueio")
    roles = roles_of(project)
    ents = entities(project.annotations, project.source, roles)
    by_label = {c.entity.label: c for c in object_choices(roles["residence"], ents, roles)}
    assert by_label["Fueio"].allowed and not by_label["Alfonso Fernández"].allowed
    assert "accepts only Place" in by_label["Alfonso Fernández"].reason
    assert [e.identity for e in identified_choices(roles["residence"], ents)] == ["#p1"]
    # no restriction declared: every entity, except itself (not reflexive)
    free = {c.entity.identity: c for c in object_choices(roles["buyer-of"], ents, roles, "#p1")}
    assert free["#fueio"].allowed and not free["#p1"].allowed
    assert "itself" in free["#p1"].reason


def test_relation_direction_comes_from_the_mapping_only_when_loaded():
    roles = classify(profile())
    rule = profile().rule_for_type("buyer-of")
    assert describe_relation(roles["buyer-of"], "A", ["B"]) == "A → Buyer of → B"
    preds = relation_predicates(rule, "corresp", mapping(inverse=True))
    text = describe_relation(roles["buyer-of"], "A", ["B"], preds)
    assert text.startswith("B → ex:buyer → A") and "from the object to the subject" in text
    preds = relation_predicates(profile().rule_for_type("residence"), "corresp", mapping())
    assert describe_relation(roles["residence"], "A", ["B"], preds).startswith(
        "A → ex:residesIn → B")


def test_relations_can_be_created_and_saved_without_mapping(project, tmp_path):
    person = add_entity(project, "Alfonso Fernández", "person")
    place = add_entity(project, "Fueio", "place")
    target = evidence_span([person], place, project.annotations)
    props = {"ref": person.properties["ref"], "corresp": f"#{place.id}"}
    roles = roles_of(project)
    assert check_new("residence", props, target, project.annotations, project.source,
                     roles) == []
    rel = project.annotate(target, "residence", props)
    ents = entities(project.annotations, project.source, roles)
    assert reads_as(rel, project.annotations, project.source, roles, ents) == \
        "Alfonso Fernández → Residence → Fueio"
    save_project(project, tmp_path / "p")
    reopened = open_project(tmp_path / "p")
    assert reopened.annotation(rel.id).properties == props
    reopened.generate_tei()
    assert reopened.validate_tei().conforms


# --- integrity --------------------------------------------------------------------------
def test_integrity_reports_restrictions_dangling_references_and_conflicts(project):
    person = add_entity(project, "Alfonso Fernández", "person", "#p1")
    place = add_entity(project, "Fueio", "place", "#fueio")
    roles = roles_of(project)
    assert check_integrity(project.annotations, project.source, roles) == []
    # a family name owned by a place, a residence pointing to a person
    bad_owner = check_new("family-name", {"ref": "#fueio"}, span(project.source, "Fernández"),
                          project.annotations, project.source, roles)
    assert any("accepts only Person as owner" in i.message for i in bad_owner)
    bad_object = check_new("residence", {"ref": "#p1", "corresp": f"#{person.id}"},
                           span(project.source, "Alfonso Fernández vende"),
                           project.annotations, project.source, roles)
    assert any("accepts only Place as object" in i.message for i in bad_object)
    missing = check_new("residence", {}, span(project.source, "vende"), project.annotations,
                        project.source, roles)
    assert {"choose the subject entity", "choose the object entity"} <= {
        i.message for i in missing}
    # deleting the object leaves a dangling pointer, reported, not hidden
    rel = project.annotate(span(project.source, "Alfonso Fernández vende a Juan la viña de "
                                                "Fueio"),
                           "residence", {"ref": "#p1", "corresp": f"#{place.id}"})
    project.delete_annotation(place.id)
    issues = check_integrity(project.annotations, project.source, roles)
    assert [(i.annotation_id, "does not exist" in i.message) for i in issues] == [
        (rel.id, True)]
    # the same identifier for two entity types is an identity conflict
    project.annotate(span(project.source, "Juan"), "place", {"ref": "#p1"})
    conflicts = [i for i in check_integrity(project.annotations, project.source, roles)
                 if "identity conflict" in i.message]
    assert len(conflicts) == 2


def test_typed_values_and_cardinality_come_from_the_profile(source):
    data = {"annotation_contract": 1, "id": "x", "version": "1", "rules": rules() + [
        {"id": "age", "annotation_type": "age", "label": "Age", "element": "rs",
         "attributes": {"type": {"fixed": "age"}, "ref": {}},
         "semantics": {"category": "property", "owner": "ref", "value": {"source": "text"},
                       "datatype": "integer", "max_per_owner": 1}}]}
    p = Project(source, profile_from_dict(data, LINKED_CATALOGUE.schema_path))
    add_entity(p, "Alfonso Fernández", "person", "#p1")
    roles = roles_of(p)
    bad = check_new("age", {"ref": "#p1"}, span(p.source, "Juan"), p.annotations, p.source,
                    roles)
    assert any("not a valid integer" in i.message for i in bad)
    p.annotate(span(p.source, "Fueio"), "age", {"ref": "#p1"})  # stored anyway by the core
    p.annotate(span(p.source, "viña"), "age", {"ref": "#p1"})
    messages = {i.message for i in check_integrity(p.annotations, p.source, roles)}
    assert any("at most 1" in m for m in messages)


# --- renaming ------------------------------------------------------------------------
def test_rename_updates_copies_and_keeps_pointers(source, tmp_path):
    project = Project(source, profile(), mapping=mapping())
    person = add_entity(project, "Alfonso Fernández", "person")
    place = add_entity(project, "Fueio", "place")
    old = person.properties["ref"]
    project.annotate(span(project.source, "Fernández"), "family-name", {"ref": old})
    rel = project.annotate(evidence_span([person], place, project.annotations), "residence",
                           {"ref": old, "corresp": f"#{place.id}"})
    project.annotate(span(project.source, "Alfonso"), "person", {"ref": old})
    plan = rename_entity(project, old, "#D93P157")
    assert (len(plan.mentions), len(plan.properties), len(plan.relation_subjects)) == (2, 1, 1)
    assert all(a.properties["ref"] != old for a in project.annotations)
    assert project.annotation(rel.id).properties["corresp"] == f"#{place.id}"
    plan = plan_rename(place.properties["ref"], "#Fueio", project.annotations,
                       roles_of(project), project.mapping)
    assert plan.pointing == (rel.id,) and not plan.blockers
    project.generate_tei()
    project.generate_rdf()
    assert any(str(s).endswith("D93P157") for s, _, _ in project.rdf)
    save_project(project, tmp_path / "p")
    assert {a.properties.get("ref") for a in open_project(tmp_path / "p").annotations} == \
        {"#D93P157", place.properties["ref"]}


def test_rename_is_refused_with_reasons(source):
    project = Project(source, profile(), mapping=mapping())
    a = add_entity(project, "Alfonso Fernández", "person", "#p1")
    add_entity(project, "Juan", "person", "#p2")
    roles = roles_of(project)
    for new, reason in (("#p2", "already the identifier"), ("has space", "spaces"),
                        ("nope:x", "does not resolve"), ("#p1", "same as the current")):
        plan = plan_rename("#p1", new, project.annotations, roles, project.mapping)
        assert any(reason in b for b in plan.blockers), (new, plan.blockers)
    with pytest.raises(WorkflowError, match="already the identifier"):
        rename_entity(project, "#p1", "#p2")
    assert project.annotation(a.id).properties["ref"] == "#p1"
    plan = plan_rename("#unknown", "#x", project.annotations, roles, project.mapping)
    assert any("no entity" in b for b in plan.blockers)


def test_rename_without_mapping(project):
    add_entity(project, "Alfonso Fernández", "person")
    rename_entity(project, "#person-1", "#alfonso")
    assert [a.properties["ref"] for a in project.annotations] == ["#alfonso"]


def test_rename_refused_when_a_mapping_rule_selects_the_identifier(project):
    add_entity(project, "Fueio", "place", "#Fueio")
    m = mapping_from_dict({
        "id": "m", "version": "1", "base": "http://example.org/",
        "namespaces": {"ex": "http://example.org/"},
        "rules": [{"id": "place", "element": "placeName",
                   "subject": {"source": "attribute", "attribute": "ref"}, "types": ["ex:Place"],
                   "properties": []},
                  {"id": "vocab", "element": "placeName", "match": {"attribute": "ref",
                                                                     "equals": "#Fueio"},
                   "subject": {"source": "attribute", "attribute": "ref"},
                   "properties": [{"predicate": "ex:label", "source": "constant",
                                   "value": "Fueio"}]}]})
    project.set_mapping(m)
    plan = plan_rename("#Fueio", "#F", project.annotations, roles_of(project), m)
    assert any("vocab" in b for b in plan.blockers)


# --- evidence, preview and the entity view -------------------------------------------
def test_evidence_span_never_crosses_annotations(project):
    person = add_entity(project, "Alfonso Fernández", "person", "#p1")
    place = add_entity(project, "Fueio", "place", "#f")
    project.annotate(span(project.source, "Juan la"), "note", {"ref": "#n"})
    assert evidence_span([person], place, project.annotations) is not None
    project.annotate(span(project.source, "Fueio."), "note", {"ref": "#n2"})
    p2 = add_entity(project, "Juan", "person", "#juan")
    assert project.annotate(span(project.source, "vende a"), "note", {"ref": "#n3"})
    assert evidence_span([p2], person, project.annotations) is None


def test_preview_says_what_is_missing_and_changes_nothing(project):
    person = add_entity(project, "Alfonso Fernández", "person", "#p1")
    place = add_entity(project, "Fueio", "place", "#fueio")
    target = evidence_span([person], place, project.annotations)
    props = {"ref": "#p1", "corresp": f"#{place.id}"}
    pv = preview(project, "residence", props, target)  # no mapping
    assert pv.statement == "Alfonso Fernández (#p1) → Residence → Fueio"
    assert pv.triples == () and pv.messages == (NO_MAPPING_MESSAGE,)
    project.set_mapping(mapping())
    before = project.annotations
    pv = preview(project, "residence", props, target)
    assert pv.triples == ("ex:p1 ex:residesIn ex:fueio .",)
    assert pv.statement.startswith("Alfonso Fernández (#p1) → ex:residesIn → Fueio")
    assert project.annotations == before
    pv = preview(project, "note", {"ref": "#p1"}, span(project.source, "vende"))
    assert pv.triples == () and "has no rule for “Note”" in pv.messages[0]
    pv = preview(project, "residence", {"ref": "#p1", "corresp": f"#{person.id}"},
                 span(project.source, "Alfonso Fernández vende"))
    assert pv.triples == () and "cannot be generated" in pv.messages[0]


def test_inverse_relation_preview(source):
    p = Project(source, profile(), mapping=mapping(inverse=True))
    juan = add_entity(p, "Juan", "person", "#juan")
    alf = add_entity(p, "Alfonso Fernández", "person", "#p1")
    target = evidence_span([alf], juan, p.annotations)
    pv = preview(p, "buyer-of", {"ref": "#p1", "corresp": f"#{juan.id}"}, target)
    assert pv.triples == ("ex:juan ex:buyer ex:p1 .",)


def test_entity_overview_lists_mentions_properties_relations_and_evidence(project):
    person = add_entity(project, "Alfonso Fernández", "person", "#p1")
    place = add_entity(project, "Fueio", "place", "#fueio")
    name = project.annotate(span(project.source, "Fernández"), "family-name", {"ref": "#p1"})
    rel = project.annotate(evidence_span([person], place, project.annotations), "residence",
                           {"ref": "#p1", "corresp": f"#{place.id}"})
    roles = roles_of(project)
    ents = entities(project.annotations, project.source, roles)
    view = overview(ents[0], project.annotations, project.source, roles, ents)
    assert [i.annotation_id for i in view.mentions] == [person.id]
    assert [(i.annotation_id, i.text) for i in view.properties] == [
        (name.id, "Family name: Fernández → Alfonso Fernández")]
    assert [i.annotation_id for i in view.outgoing] == [rel.id]
    assert view.outgoing[0].passage == project.annotation(rel.id).annotated_text(project.source)
    fueio = next(e for e in ents if e.identity == "#fueio")
    assert [i.annotation_id for i in overview(fueio, project.annotations, project.source, roles,
                                              ents).incoming] == [rel.id]


def test_profiles_with_inconsistent_semantics_are_reported():
    bad = rules()
    bad[2]["semantics"]["owners"] = ["note"]  # markup is not an entity type
    bad[3]["semantics"]["object"] = "ref"  # not a pointer attribute
    data = {"annotation_contract": 1, "id": "bad", "version": "1", "rules": bad}
    issues = [i for i in check_profile(profile_from_dict(data, LINKED_CATALOGUE.schema_path))
              if i.check == "semantics"]
    messages = " | ".join(i.message for i in issues)
    assert "'note' is not an entity type" in messages
    assert "must be a pointer attribute" in messages
    assert check_profile(profile()) == []
