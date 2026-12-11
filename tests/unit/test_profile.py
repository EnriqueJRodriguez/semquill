import json

import pytest
from lxml import etree

from semquill.domain.annotation import AnnotationError, AnnotationSet, Target
from semquill.domain.profile import AttributeSpec, ProfileError, ProfileRule, TEIProfile
from semquill.profiles.loader import builtin_profile, load_profile


def write_profile(tmp_path, **overrides):
    (tmp_path / "s.rng").write_text(
        '<element name="x" xmlns="http://relaxng.org/ns/structure/1.0"><empty/></element>',
        encoding="utf-8",
    )
    data = {
        "id": "custom",
        "version": 2,
        "schema": "s.rng",
        "rules": [
            {
                "id": "letter-sender",
                "annotation_type": "sender",
                "element": "persName",
                "attributes": {
                    "ref": {"required": True},
                    "role": {"values": ["sender", "recipient"]},
                },
            }
        ],
    }
    data.update(overrides)
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_builtin_profile_loads_with_compilable_schema():
    p = builtin_profile()
    assert p.id == "tei-minimal"
    assert p.annotation_types == ["person", "place", "organisation", "date"]
    assert p.rule_for_type("person").element == "persName"
    etree.RelaxNG(etree.parse(str(p.schema_path)))  # compiles


def test_custom_profile_from_any_path(tmp_path):
    p = load_profile(write_profile(tmp_path))
    assert p.version == "2"
    assert p.schema_path == (tmp_path / "s.rng").resolve()
    rule = p.rule("letter-sender")
    assert rule.attribute("ref") == AttributeSpec("ref", required=True)
    assert rule.attribute("role").values == ("sender", "recipient")


def test_check_properties():
    rule = load_profile_rule()
    assert rule.check_properties({"ref": "#a", "role": "sender"}) == []
    assert len(rule.check_properties({})) == 1  # ref required
    assert len(rule.check_properties({"ref": "#a", "role": "x"})) == 1
    assert len(rule.check_properties({"ref": "#a", "bogus": "1"})) == 1


def load_profile_rule():
    return ProfileRule(
        "r", "sender", "persName",
        attributes=(AttributeSpec("ref", True), AttributeSpec("role", values=("sender",))),
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"schema": "missing.rng"},
        {"rules": [{"id": "a"}]},
        {"rules": [{"id": "a", "annotation_type": "t", "element": "bad name"}]},
        {"rules": [{"id": "a", "annotation_type": "t", "element": "e", "attributes": {"id": {}}}]},
        {"rules": [
            {"id": "a", "annotation_type": "t", "element": "e"},
            {"id": "b", "annotation_type": "t", "element": "f"},
        ]},
    ],
)
def test_invalid_profiles_rejected(tmp_path, overrides):
    with pytest.raises(ProfileError):
        load_profile(write_profile(tmp_path, **overrides))


def test_annotation_set_enforces_profile(source, tmp_path):
    profile = load_profile(write_profile(tmp_path))
    anns = AnnotationSet(source, profile)
    a = anns.create(Target("b1", 0, 12), "sender", {"ref": "#ada"})
    assert a.profile_rule_id == "letter-sender"
    with pytest.raises(AnnotationError):
        anns.create(Target("b1", 22, 37), "unknown-type")
    with pytest.raises(AnnotationError):
        anns.create(Target("b1", 22, 37), "sender")  # missing required ref
    with pytest.raises(AnnotationError):
        anns.modify(a.id, properties={"ref": "#ada", "role": "nope"})
    assert anns.get(a.id).properties == {"ref": "#ada"}


def test_explicit_rule_id_must_match_profile(source):
    from semquill.domain.annotation import Annotation

    anns = AnnotationSet(source, builtin_profile())
    ok = anns.add(Annotation("ann-1", Target("b1", 0, 3), "person", profile_rule_id="person"))
    assert ok.profile_rule_id == "person"
    with pytest.raises(AnnotationError):
        anns.add(Annotation("ann-2", Target("b2", 0, 6), "place", profile_rule_id="person"))


def test_changing_type_rederives_rule(source):
    anns = AnnotationSet(source, builtin_profile())
    a = anns.create(Target("b2", 0, 6), "person")
    assert anns.modify(a.id, type="place").profile_rule_id == "place"


def test_profile_to_dict_round_trip(tmp_path):
    from semquill.profiles.loader import profile_to_dict

    for original in (builtin_profile(), load_profile(write_profile(tmp_path))):
        out = tmp_path / "copy"
        out.mkdir(exist_ok=True)
        (out / "schema.rng").write_bytes(original.schema_path.read_bytes())
        (out / "profile.json").write_text(
            json.dumps(profile_to_dict(original, "schema.rng")), encoding="utf-8"
        )
        reloaded = load_profile(out / "profile.json")
        assert reloaded.schema_path == (out / "schema.rng").resolve()
        assert (reloaded.id, reloaded.version, reloaded.label, reloaded.rules) == (
            original.id, original.version, original.label, original.rules,
        )


def test_attribute_labels_and_descriptions_are_optional(tmp_path):
    from semquill.profiles.loader import profile_to_dict

    person = builtin_profile().rule("person")
    ref, when = person.attribute("ref"), person.attribute("when")
    assert (ref.display_label, when.display_label) == ("Entity reference", "Associated date")
    assert "entity" in ref.description
    # TEI @when is generic: the profile must not give it mapping-specific meaning.
    assert "date associated" in when.description and "birth" not in when.description.lower()

    plain = load_profile(write_profile(tmp_path))  # no descriptive metadata
    spec = plain.rules[0].attributes[0]
    assert (spec.label, spec.description) == ("", "")
    assert spec.display_label == f"TEI attribute: @{spec.name}"
    attrs = profile_to_dict(plain, "s.rng")["rules"][0]["attributes"]
    assert all(set(a) <= {"required", "values"} for a in attrs.values())  # stored as before


def test_non_string_attribute_label_rejected(tmp_path):
    path = write_profile(tmp_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    rule = data["rules"][0]
    name = next(iter(rule["attributes"]))
    rule["attributes"][name]["label"] = 3
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ProfileError):
        load_profile(path)


def test_annotation_type_descriptions(tmp_path):
    from semquill.profiles.loader import profile_to_dict

    profile = builtin_profile()
    person = profile.rule("person")
    assert (person.display_label, person.element) == ("Personal name", "persName")
    assert "person's name occurring in the source text" in person.display_description
    # persName marks a name in the document; RDF meaning belongs to the mapping
    assert "mapping" in person.description
    assert [profile.rule(r).display_label for r in ("place", "organisation", "date")] == [
        "Place name", "Organisation name", "Date"]
    assert profile.display_name == profile.label

    plain = load_profile(write_profile(tmp_path))  # no descriptive metadata
    rule = plain.rules[0]
    assert rule.description == ""
    assert "defined by the active profile" in rule.display_description
    assert f"<{rule.element}>" in rule.display_description
    assert "description" not in profile_to_dict(plain, "s.rng")["rules"][0]


def test_profile_display_name_falls_back_to_id():
    p = TEIProfile("my-profile", "1", builtin_profile().schema_path)
    assert p.display_name == "my-profile"


def test_descriptive_metadata_survives_save_and_reopen(tmp_path):
    from semquill.importers.txt import import_txt
    from semquill.project.persistence import open_project, save_project
    from semquill.project.project import Project

    (tmp_path / "doc.txt").write_text("Lorca", encoding="utf-8")
    project = Project(import_txt(tmp_path / "doc.txt"), builtin_profile())
    save_project(project, tmp_path / "p")
    reopened = open_project(tmp_path / "p").profile
    assert reopened.rules == builtin_profile().rules
    assert reopened.label == builtin_profile().label
