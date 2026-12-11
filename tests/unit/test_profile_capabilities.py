"""Capability contract: supported constructions, catalogue, four separate checks."""

import json
from dataclasses import replace

import pytest

from semquill.domain.profile import AttributeSpec, ProfileError, ProfileRule
from semquill.profiles import capabilities as caps
from semquill.profiles.capabilities import (
    MINIMAL_CATALOGUE,
    catalogue_for_schema,
    check_profile,
    duplicate_profile,
    preview,
)
from semquill.profiles.loader import builtin_profile, load_profile, profile_to_dict


def rule(rid="correspondent", element="persName", *attrs, **kw):
    return ProfileRule(rid, rid, element, kw.pop("label", rid.title()),
                       tuple(AttributeSpec(a) for a in attrs), **kw)


def custom(*rules):
    return replace(builtin_profile(), id="custom", rules=rules)


def test_builtin_profile_is_within_the_contract():
    profile = builtin_profile()
    assert check_profile(profile) == []
    assert all(r.construction == "inline-span" for r in profile.rules)
    assert catalogue_for_schema(profile.schema_path) is MINIMAL_CATALOGUE


def test_existing_profile_files_stay_compatible(tmp_path):
    # files written before constructions existed load as inline spans and are
    # written back unchanged
    profile = builtin_profile()
    data = profile_to_dict(profile, "s.rng")
    assert all("construction" not in r for r in data["rules"])
    explicit = profile_to_dict(profile, "s.rng", explicit=True)
    assert all(r["construction"] == "inline-span" for r in explicit["rules"])


@pytest.mark.parametrize("construction", ["apparatus", "empty-element", "anything-else"])
def test_unsupported_constructions_are_rejected_on_load(tmp_path, construction):
    (tmp_path / "s.rng").write_bytes(MINIMAL_CATALOGUE.schema_path.read_bytes())
    data = profile_to_dict(builtin_profile(), "s.rng")
    data["rules"][0]["construction"] = construction
    (tmp_path / "p.json").write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ProfileError, match=f"construction '{construction}' is not supported"):
        load_profile(tmp_path / "p.json")
    with pytest.raises(ProfileError):
        rule(construction=construction)


@pytest.mark.parametrize("element, fragment", [
    ("app", "critical apparatus"),
    ("pb", "empty or milestone"),
    ("correspDesc", "correspDesc"),
    ("rs", "not in the catalogue"),
])
def test_unsupported_elements_are_rejected(element, fragment):
    (issue,) = check_profile(custom(rule("variant", element)))
    assert issue.check == "schema" and issue.rule_id == "variant"
    assert fragment in issue.message


def test_attributes_are_limited_per_element():
    issues = check_profile(custom(rule("location", "placeName", "ref", "when")))
    assert [(i.check, i.rule_id, i.attribute) for i in issues] == [
        ("schema", "location", "when")]
    assert "allowed: @ref" in issues[0].message


def test_closed_value_lists_are_not_offered():
    r = ProfileRule("t", "t", "persName", "T", (AttributeSpec("ref", values=("#a",)),))
    (issue,) = check_profile(custom(r))
    assert issue.attribute == "ref" and "closed value lists" in issue.message


def test_configuration_problems_name_the_type():
    issues = check_profile(replace(custom(rule("x", "date", label=" ")), id="bad id"))
    assert {i.check for i in issues} == {"configuration"}
    assert any("identifier 'bad id'" in i.message for i in issues)
    assert any(i.rule_id == "x" and "label is empty" in i.message for i in issues)


def test_unsupported_schema_is_reported(tmp_path):
    other = tmp_path / "other.rng"
    other.write_bytes(MINIMAL_CATALOGUE.schema_path.read_bytes() + b"<!-- changed -->")
    issues = check_profile(replace(custom(rule()), schema_path=other))
    assert [i.check for i in issues] == ["schema"]
    assert "not a supported schema" in issues[0].message


def test_representative_validation_is_a_separate_check(monkeypatch):
    # A (wrong) catalogue that claims @when is allowed on <placeName>: the schema
    # check passes, but the generated representative TEI fails Relax NG.
    elements = dict(MINIMAL_CATALOGUE.elements)
    elements["placeName"] = replace(elements["placeName"], attributes=("ref", "when"))
    monkeypatch.setattr(caps, "CATALOGUES", (replace(MINIMAL_CATALOGUE, elements=elements),))
    issues = check_profile(custom(rule("location", "placeName", "when")))
    assert [i.check for i in issues] == ["validation"]
    assert "representative TEI does not pass the schema" in issues[0].message


def test_preview_uses_the_real_generator_and_schema():
    profile = custom(rule("correspondent", "persName", "ref", "when", label="Correspondent"))
    p = preview(profile, profile.rules[0])
    assert p.conforms and p.messages == ()
    assert p.fragment == ('<p xml:id="b1"><persName xml:id="example" ref="#example" '
                          'when="1902-03-12">Example passage</persName>.</p>')
    bare = preview(profile, profile.rules[0], with_attributes=False)
    assert '<persName xml:id="example">Example passage</persName>' in bare.fragment


def test_duplicate_needs_a_new_identifier():
    original = builtin_profile()
    copy = duplicate_profile(original, "historical-correspondence", "Historical correspondence",
                             "Letters")
    assert (copy.id, copy.label, copy.description, copy.version) == (
        "historical-correspondence", "Historical correspondence", "Letters", "1")
    assert copy.rules == original.rules and builtin_profile() == original
    with pytest.raises(ProfileError):
        duplicate_profile(original, original.id)
