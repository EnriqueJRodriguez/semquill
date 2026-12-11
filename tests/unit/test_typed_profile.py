"""Fixed attribute values and the typed-reference catalogue (<rs>, @type)."""

import json
from dataclasses import replace

import pytest

from semquill.domain.annotation import AnnotationError, AnnotationSet, Target
from semquill.domain.profile import AttributeSpec, ProfileError, ProfileRule
from semquill.domain.source import Block, BlockType, SourceDocument
from semquill.profiles.capabilities import (
    MINIMAL_CATALOGUE,
    TYPED_CATALOGUE,
    catalogue_for_schema,
    check_profile,
    preview,
)
from semquill.profiles.loader import builtin_profile, load_profile, profile_to_dict
from semquill.tei.generator import generate_tei
from semquill.validation.relaxng import validate_tei


def mention(rid, value, *extra):
    return ProfileRule(rid, rid, "rs", rid.replace("-", " ").capitalize(),
                       (AttributeSpec("type", fixed=value), AttributeSpec("ref"), *extra))


def typed(*rules):
    return replace(builtin_profile(), id="typed", schema_path=TYPED_CATALOGUE.schema_path,
                   rules=rules)


TYPED = typed(mention("person-mention", "person"), mention("place-mention", "place"))


@pytest.fixture
def source():
    return SourceDocument("d", "l.txt", "text/plain", "txt", "1", "sha256:0", (
        Block("b1", BlockType.PARAGRAPH, "Estimada Clara, escribo desde Toledo.", 0),))


def test_typed_schema_is_a_separate_verified_catalogue():
    assert catalogue_for_schema(TYPED_CATALOGUE.schema_path) is TYPED_CATALOGUE
    assert TYPED_CATALOGUE.sha256 != MINIMAL_CATALOGUE.sha256
    assert "rs" not in MINIMAL_CATALOGUE.elements  # the bundled minimal schema is unchanged
    assert TYPED_CATALOGUE.element("rs").attributes == ("type", "ref")
    assert {k: v for k, v in TYPED_CATALOGUE.elements.items() if k != "rs"} == \
        MINIMAL_CATALOGUE.elements
    assert TYPED_CATALOGUE.attributes["type"].fixable
    assert not TYPED_CATALOGUE.attributes["ref"].fixable


def test_two_types_may_share_rs_with_distinct_fixed_types():
    assert check_profile(TYPED) == []
    assert TYPED.rule("person-mention").fixed_attributes == {"type": "person"}
    assert [a.name for a in TYPED.rule("person-mention").editable_attributes] == ["ref"]
    p = preview(TYPED, TYPED.rule("place-mention"))
    assert p.conforms and '<rs xml:id="example" type="place" ref="#example">' in p.fragment


def test_generator_writes_fixed_values_and_annotations_cannot_set_them(source):
    anns = AnnotationSet(source, TYPED)
    clara = anns.create(Target("b1", 9, 14), "person-mention", {"ref": "#clara"})
    anns.create(Target("b1", 30, 36), "place-mention", {"ref": "#toledo"})
    tei = generate_tei(source, anns, TYPED)
    assert validate_tei(tei, TYPED.schema_path).conforms
    text = tei.to_string()
    assert f'<rs xml:id="{clara.id}" type="person" ref="#clara">Clara</rs>' in text
    assert 'type="place" ref="#toledo">Toledo</rs>' in text
    with pytest.raises(AnnotationError, match="fixed by the profile"):
        anns.create(Target("b1", 0, 8), "person-mention", {"type": "place"})


@pytest.mark.parametrize("spec, message", [
    (dict(fixed=""), "non-empty"),
    (dict(fixed="person", required=True), "cannot also be required"),
    (dict(fixed="person", values=("person",)), "value list"),
])
def test_conflicting_fixed_attribute_definitions_are_rejected(spec, message):
    with pytest.raises(ProfileError, match=message):
        AttributeSpec("type", **spec)


@pytest.mark.parametrize("rule, fragment", [
    (ProfileRule("x", "x", "rs", "X", (AttributeSpec("type", fixed="dos palabras"),)),
     "is not a valid @type"),
    (ProfileRule("x", "x", "rs", "X", (AttributeSpec("ref", fixed="#a"),)),
     "@ref cannot have a fixed value"),
    (ProfileRule("x", "x", "persName", "X", (AttributeSpec("type", fixed="person"),)),
     "@type is not allowed on <persName>"),
    (ProfileRule("x", "x", "rs", "X", (AttributeSpec("when"),)),
     "@when is not allowed on <rs>"),
    (ProfileRule("x", "x", "name", "X"), "not in the catalogue"),
])
def test_contract_violations_are_reported(rule, fragment):
    (issue,) = check_profile(typed(rule))
    assert issue.check == "schema" and fragment in issue.message


def test_rs_is_unavailable_with_the_minimal_schema():
    profile = replace(TYPED, schema_path=MINIMAL_CATALOGUE.schema_path)
    issues = check_profile(profile)
    assert {i.rule_id for i in issues} == {"person-mention", "place-mention"}
    assert all("<rs>" in i.message for i in issues)


def test_type_without_fixed_value_is_supported():
    profile = typed(ProfileRule("ref", "ref", "rs", "Reference",
                                (AttributeSpec("type"), AttributeSpec("ref"))))
    assert check_profile(profile) == []


def test_duplicate_type_ids_are_rejected():
    with pytest.raises(ProfileError, match="duplicate rule"):
        typed(mention("person-mention", "person"), mention("person-mention", "place"))


def test_fixed_values_round_trip_and_legacy_profiles_are_unchanged(tmp_path):
    (tmp_path / "s.rng").write_bytes(TYPED_CATALOGUE.schema_path.read_bytes())
    data = profile_to_dict(TYPED, "s.rng")
    attrs = data["rules"][0]["attributes"]
    assert attrs["type"] == {"required": False, "fixed": "person"}
    (tmp_path / "p.json").write_text(json.dumps(data), encoding="utf-8")
    assert load_profile(tmp_path / "p.json").rules == TYPED.rules
    legacy = profile_to_dict(builtin_profile(), "s.rng")
    assert all("fixed" not in a for r in legacy["rules"] for a in r["attributes"].values())
