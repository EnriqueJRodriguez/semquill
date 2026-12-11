"""Profile contract: categories, identifiers and datatypes in profile JSON."""

import json

import pytest

from semquill.domain.profile import (
    AttributeSpec,
    ProfileError,
    ProfileRule,
    Semantics,
    datatype_problem,
)
from semquill.profiles.capabilities import LINKED_CATALOGUE
from semquill.profiles.loader import load_profile, profile_from_dict, profile_to_dict
from semquill.profiles.package import PackageError, export_package, read_package

SCHEMA = LINKED_CATALOGUE.schema_path


def data(**extra):
    rules = [
        {"id": "person", "annotation_type": "person", "label": "Person", "element": "persName",
         "attributes": {"ref": {"required": False}},
         "semantics": {"category": "entity", "identity": "ref", "order": 1}},
        {"id": "age", "annotation_type": "age", "label": "Age", "element": "rs",
         "attributes": {"type": {"required": False, "fixed": "age"},
                        "ref": {"required": False}},
         "semantics": {"category": "property", "owner": "ref", "owners": ["person"],
                       "value": {"source": "text"}, "datatype": "integer",
                       "max_per_owner": 1}},
        {"id": "knows", "annotation_type": "knows", "label": "Knows", "element": "rs",
         "attributes": {"type": {"required": False, "fixed": "knows"},
                        "ref": {"required": False}, "corresp": {"required": False}},
         "semantics": {"category": "relation", "subject": "ref", "object": "corresp",
                       "subjects": ["person"], "objects": ["person"], "max_objects": 2}},
        {"id": "date", "annotation_type": "date", "label": "Date", "element": "date",
         "attributes": {"when": {"required": False, "datatype": "date"}},
         "semantics": {"category": "markup"}},
    ]
    return {"annotation_contract": 1, "id": "contract", "version": "1", "label": "Contract",
            "schema": "tei_linked.rng", "rules": rules} | extra


def test_round_trip_keeps_semantics_and_omits_defaults():
    profile = profile_from_dict(data(identifiers={"template": "#p-{type}-{n}"}), SCHEMA)
    assert profile.categorised and profile.identifier_template == "#p-{type}-{n}"
    age = profile.rule_for_type("age").semantics
    assert (age.category, age.owners, age.datatype, age.max_per_owner) == (
        "property", ("person",), "integer", 1)
    out = profile_to_dict(profile, "tei_linked.rng")
    assert out["annotation_contract"] == 1
    assert out["identifiers"] == {"template": "#p-{type}-{n}"}
    assert [r["semantics"] for r in out["rules"]] == [r["semantics"] for r in data()["rules"]]
    assert out["rules"][3]["attributes"]["when"]["datatype"] == "date"
    assert profile_from_dict(out, SCHEMA) == profile


def test_legacy_profiles_are_written_exactly_as_before():
    legacy = {k: v for k, v in data().items() if k != "annotation_contract"}
    for rule in legacy["rules"]:
        del rule["semantics"]
        for spec in rule["attributes"].values():
            spec.pop("datatype", None)
    with pytest.raises(ProfileError):  # semantics without contract are refused …
        profile_from_dict({**legacy, "rules": data()["rules"]}, SCHEMA)
    profile = profile_from_dict(legacy, SCHEMA)  # … a plain legacy profile is not
    assert not profile.categorised and profile.rule_for_type("person").category is None
    out = profile_to_dict(profile, "tei_linked.rng")
    assert "annotation_contract" not in out and "identifiers" not in out
    assert all("semantics" not in r for r in out["rules"])


@pytest.mark.parametrize("change, message", [
    (lambda d: d["rules"][0]["semantics"].update(category="thing"), "category"),
    (lambda d: d["rules"][1]["semantics"].update(datatype="money"), "datatype"),
    (lambda d: d["rules"][1]["semantics"].pop("owner"), "owner"),
    (lambda d: d["rules"][2]["semantics"].pop("object"), "subject' and 'object"),
    (lambda d: d["rules"][2]["semantics"].update(colour="red"), "unknown key"),
    (lambda d: d["rules"][1]["semantics"].update(max_per_owner=0), "positive integer"),
    (lambda d: d.update(annotation_contract=7), "not supported"),
    (lambda d: d.update(identifiers={"template": "#fixed"}), "{n}"),
])
def test_invalid_contracts_are_refused(change, message):
    d = data()
    change(d)
    with pytest.raises(ProfileError, match=message):
        profile_from_dict(d, SCHEMA)


def test_datatypes_are_checked_when_values_are_entered():
    assert datatype_problem("integer", "12") is None
    assert "not a valid integer" in datatype_problem("integer", "doce")
    assert datatype_problem("date", "1348-05-29") is None and datatype_problem("date", "1348")\
        is None
    assert datatype_problem("date", "29 May") is not None
    assert datatype_problem("boolean", "true") is None and datatype_problem("iri", "#x") is None
    rule = ProfileRule("d", "d", "date", attributes=(AttributeSpec("when", datatype="date"),))
    assert rule.check_properties({"when": "1348-05-29"}) == []
    assert "not a valid date" in rule.check_properties({"when": "mayo"})[0]
    with pytest.raises(ProfileError):
        Semantics("property", owner="ref", value_source="attribute")  # needs its name


def test_packages_accept_contract_keys_and_stay_strict(tmp_path):
    (tmp_path / "tei_linked.rng").write_bytes(SCHEMA.read_bytes())
    (tmp_path / "profile.json").write_text(json.dumps(data()), encoding="utf-8")
    profile = load_profile(tmp_path / "profile.json")
    package = export_package(profile, tmp_path / "p.zip")
    imported = read_package(package)
    assert imported.rule_for_type("knows").semantics == profile.rule_for_type("knows").semantics
    bad = data()
    bad["rules"][0]["semantics"]["identity"] = "corresp"  # a pointer cannot be the identity
    (tmp_path / "bad.json").write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(PackageError, match="semantics"):
        export_package(load_profile(tmp_path / "bad.json"), tmp_path / "bad.zip")
