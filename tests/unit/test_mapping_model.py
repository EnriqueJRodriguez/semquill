import copy
import json

import pytest

from semquill.domain.mapping import (
    MappingError,
    MappingRule,
    PropertyRule,
    SubjectRule,
)
from semquill.mapping.serialization import (
    dump_mapping,
    load_mapping,
    mapping_from_dict,
    mapping_to_dict,
    save_mapping,
)

VALID = {
    "id": "mapping-a",
    "version": "1",
    "base": "https://example.org/id/",
    "namespaces": {
        "schema": "https://schema.org/",
        "xsd": "http://www.w3.org/2001/XMLSchema#",
    },
    "rules": [
        {
            "id": "person",
            "element": "persName",
            "subject": {"source": "attribute", "attribute": "ref"},
            "types": ["schema:Person"],
            "properties": [
                {"predicate": "schema:name", "source": "text"},
                {"predicate": "schema:birthDate", "source": "attribute", "attribute": "when",
                 "datatype": "xsd:date"},
                {"predicate": "schema:sameAs", "source": "attribute", "attribute": "ref",
                 "term": "iri"},
            ],
        },
        {
            "id": "place",
            "element": "placeName",
            "subject": {"source": "xml_id"},
            "types": ["schema:Place"],
            "properties": [],
        },
    ],
}


def variant(change):
    data = copy.deepcopy(VALID)
    change(data)
    return data


def test_valid_mapping_parses():
    m = mapping_from_dict(VALID)
    assert (m.id, m.version, m.base) == ("mapping-a", "1", "https://example.org/id/")
    assert [r.id for r in m.rules] == ["person", "place"]
    person = m.rule("person")
    assert person.element == "persName"
    assert person.subject == SubjectRule("attribute", "ref")
    assert person.types == ("schema:Person",)
    assert person.properties[1] == PropertyRule(
        "schema:birthDate", "attribute", "when", "literal", "xsd:date"
    )
    assert person.properties[2].term == "iri"
    assert m.rule("place").subject == SubjectRule("xml_id")


def test_json_round_trip_preserves_ids_and_namespaces(tmp_path):
    m = mapping_from_dict(VALID)
    assert mapping_to_dict(m) == VALID
    assert mapping_from_dict(json.loads(dump_mapping(m))) == m
    save_mapping(m, tmp_path / "m.json")
    again = load_mapping(tmp_path / "m.json")
    assert again == m
    assert dict(again.namespaces) == VALID["namespaces"]
    assert [r.id for r in again.rules] == ["person", "place"]


def test_expand_and_resolve():
    m = mapping_from_dict(VALID)
    assert m.expand("schema:Person") == "https://schema.org/Person"
    assert m.resolve_iri("#lorca") == "https://example.org/id/lorca"
    assert m.resolve_iri("schema:Thing") == "https://schema.org/Thing"
    assert m.resolve_iri("http://www.wikidata.org/entity/Q43") == "http://www.wikidata.org/entity/Q43"
    assert m.resolve_iri("urn:isbn:0451450523") == "urn:isbn:0451450523"
    for bad in ("lorca", "#", "has space:x", "", "unknown prefix", "foaf:name", "mailto:x"):
        with pytest.raises(MappingError):
            m.resolve_iri(bad)


def test_fragment_without_base_fails():
    m = mapping_from_dict(variant(lambda d: (d.pop("base"), d["rules"].pop())))
    with pytest.raises(MappingError):
        m.resolve_iri("#lorca")


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d["rules"].append(copy.deepcopy(d["rules"][0])),  # duplicate rule id
        lambda d: d["rules"][0]["types"].append("crm:E21_Person"),  # unknown prefix
        lambda d: d["rules"][0]["properties"][0].update(predicate="foaf:name"),
        lambda d: d["rules"][0]["properties"][1].update(datatype="xs:date"),
        lambda d: d["rules"][0]["types"].append("Person"),  # not a CURIE
    ],
)
def test_duplicate_ids_and_unknown_prefixes_rejected(change):
    with pytest.raises(MappingError):
        mapping_from_dict(variant(change))


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d.pop("namespaces"),
        lambda d: d.update(extra=1),
        lambda d: d.update(rules={}),
        lambda d: d.update(namespaces=[]),
        lambda d: d["namespaces"].update(bad="not-an-iri"),
        lambda d: d["namespaces"].update({"1x": "https://x.org/"}),
        lambda d: d.update(base="relative/"),
        lambda d: d.update(version=1),
        lambda d: d["rules"][0].pop("subject"),
        lambda d: d["rules"][0].update(element="bad name"),
        lambda d: d["rules"][0].update(xpath="//persName"),
        lambda d: d["rules"][0].update(types=[], properties=[]),
        lambda d: d["rules"][0].update(types="schema:Person"),
        lambda d: d["rules"][0]["subject"].update(source="random"),
        lambda d: d["rules"][0]["subject"].pop("attribute"),
        lambda d: d["rules"][1]["subject"].update(attribute="ref"),
        lambda d: d["rules"][0]["properties"][0].update(source="constant"),
        lambda d: d["rules"][0]["properties"][0].update(source="xpath"),
        lambda d: d["rules"][0]["properties"][1].pop("attribute"),
        lambda d: d["rules"][0]["properties"][0].update(term="bnode"),
        lambda d: d["rules"][0]["properties"][2].update(datatype="xsd:anyURI"),
        lambda d: d["rules"][0]["properties"][0].update(lang="es"),
        lambda d: (d.pop("base"),),  # xml_id subject requires base
        lambda d: d["rules"].append("rule"),
    ],
)
def test_malformed_mappings_rejected(change):
    with pytest.raises(MappingError):
        mapping_from_dict(variant(change))


def test_load_errors(tmp_path):
    with pytest.raises(MappingError):
        load_mapping(tmp_path / "missing.json")
    (tmp_path / "bad.json").write_text("{nope", encoding="utf-8")
    with pytest.raises(MappingError):
        load_mapping(tmp_path / "bad.json")


def test_edit_rules_and_namespaces():
    m = mapping_from_dict(VALID)
    person = m.rule("person")
    changed = m.with_namespace("crm", "http://www.cidoc-crm.org/cidoc-crm/").with_rule(
        MappingRule(person.id, person.element, person.subject, ("crm:E21_Person",))
    )
    assert [r.id for r in changed.rules] == ["person", "place"]  # replaced in place
    assert changed.rule("person").types == ("crm:E21_Person",)
    assert m.rule("person").types == ("schema:Person",)  # original untouched
    added = changed.with_rule(MappingRule("org", "orgName", SubjectRule("xml_id"), ("schema:Organization",)))
    assert [r.id for r in added.rules] == ["person", "place", "org"]
    removed = added.without_rule("place")
    assert [r.id for r in removed.rules] == ["person", "org"]
    with pytest.raises(MappingError):
        removed.without_rule("place")
    with pytest.raises(MappingError):
        m.with_rule(MappingRule("x", "persName", SubjectRule("xml_id"), ("crm:E21_Person",)))


def test_mapping_is_immutable():
    m = mapping_from_dict(VALID)
    with pytest.raises(TypeError):
        m.namespaces["evil"] = "https://evil.org/"
    with pytest.raises(AttributeError):
        m.id = "other"
