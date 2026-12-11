"""CAP-5: constant values in mapping property rules (source "constant")."""

import json

import pytest
from rdflib import RDF, Literal, URIRef

from semquill.domain.annotation import Target
from semquill.domain.mapping import MappingError, PropertyRule
from semquill.importers.txt import import_txt
from semquill.mapping.serialization import dump_mapping, mapping_from_dict, mapping_to_dict
from semquill.profiles.loader import builtin_profile
from semquill.project.project import Project

NS = {"ex": "http://example.org/", "xsd": "http://www.w3.org/2001/XMLSchema#"}
EX = "http://example.org/"


def _mapping(properties, base="http://example.org/id/"):
    return mapping_from_dict({
        "id": "m", "version": "1", "base": base, "namespaces": NS,
        "rules": [{"id": "person", "element": "persName",
                   "subject": {"source": "attribute", "attribute": "ref"},
                   "types": ["ex:Person"], "properties": properties}]})


def test_constant_literal_and_iri_are_valid():
    m = _mapping([
        {"predicate": "ex:role", "source": "constant", "value": "witness"},
        {"predicate": "ex:kind", "source": "constant", "value": "ex:Witness", "term": "iri"},
        {"predicate": "ex:year", "source": "constant", "value": "1343", "datatype": "xsd:gYear"},
    ])
    props = m.rules[0].properties
    assert [p.value for p in props] == ["witness", "ex:Witness", "1343"]


@pytest.mark.parametrize("prop", [
    {"predicate": "ex:p", "source": "constant"},                                   # no value
    {"predicate": "ex:p", "source": "constant", "value": "  "},                   # blank value
    {"predicate": "ex:p", "source": "constant", "value": "x", "attribute": "ref"},  # attribute
    {"predicate": "ex:p", "source": "text", "value": "x"},                        # value elsewhere
    {"predicate": "ex:p", "source": "constant", "value": "x", "term": "iri", "datatype": "xsd:string"},
    {"predicate": "ex:p", "source": "constant", "value": "undeclared:X", "term": "iri"},
    {"predicate": "ex:p", "source": "constant", "value": "not an iri", "term": "iri"},
    {"predicate": "ex:p", "source": "constant", "value": 7},                      # not a string
])
def test_invalid_constants_are_rejected_when_the_mapping_is_built(prop):
    with pytest.raises(MappingError):
        _mapping([prop])


def test_fragment_constant_needs_a_base():
    with pytest.raises(MappingError):
        _mapping([{"predicate": "ex:p", "source": "constant", "value": "#Sale", "term": "iri"}], base=None)


def test_serialisation_round_trip_and_unchanged_format_without_constants():
    m = _mapping([{"predicate": "ex:kind", "source": "constant", "value": "#Sale", "term": "iri"}])
    assert mapping_from_dict(json.loads(dump_mapping(m))) == m
    plain = _mapping([{"predicate": "ex:name", "source": "text"}])
    assert "value" not in json.dumps(mapping_to_dict(plain))


def test_property_rule_default_has_no_value():
    assert PropertyRule("ex:p", "text").value is None


def test_executor_emits_constants_once_per_resource_with_provenance(tmp_path):
    path = tmp_path / "t.txt"
    path.write_text("Ana y Ana firman.", encoding="utf-8")
    source = import_txt(path)
    (block,) = source.blocks
    m = _mapping([
        {"predicate": "ex:kind", "source": "constant", "value": "#Signatory", "term": "iri"},
        {"predicate": "ex:label", "source": "constant", "value": "Signatory"},
    ])
    p = Project(source, builtin_profile(), mapping=m)
    first = p.annotate(Target(block.id, 0, 3), "person", {"ref": "#ana"})
    p.annotate(Target(block.id, 6, 9), "person", {"ref": "#ana"})
    p.generate_tei()
    p.generate_rdf()
    ana = URIRef(EX + "id/ana")
    kind = (ana, URIRef(EX + "kind"), URIRef(EX + "id/Signatory"))
    assert set(p.rdf) == {(ana, RDF.type, URIRef(EX + "Person")), kind,
                          (ana, URIRef(EX + "label"), Literal("Signatory"))}
    records = p.provenance.for_triple(kind)
    assert len(records) == 2 and {r.mapping_rule_id for r in records} == {"person"}
    assert first.id in {r.annotation_id for r in records}
