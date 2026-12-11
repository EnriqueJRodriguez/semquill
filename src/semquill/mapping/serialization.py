"""JSON (de)serialisation of SemanticMapping.

This JSON is the internal storage form of the visual mapping model, not a
mapping language. Parsing is strict: unknown or missing keys fail.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from semquill.domain.mapping import (
    AttributeMatch,
    MappingError,
    MappingRule,
    PropertyRule,
    SemanticMapping,
    SubjectRule,
)

_MAPPING_KEYS = ({"id", "version", "namespaces", "rules"}, {"base"})
_RULE_KEYS = ({"id", "element", "subject"}, {"types", "properties", "match"})
_MATCH_KEYS = {"attribute", "equals"}
_SUBJECT_KEYS = ({"source"}, {"attribute"})
_PROPERTY_KEYS = ({"predicate", "source"}, {"attribute", "term", "datatype", "value", "inverse",
                                             "targets", "fallback", "contained"})


def mapping_to_dict(mapping: SemanticMapping) -> dict[str, Any]:
    data: dict[str, Any] = {"id": mapping.id, "version": mapping.version}
    if mapping.base is not None:
        data["base"] = mapping.base
    data["namespaces"] = dict(mapping.namespaces)
    data["rules"] = [_rule_to_dict(r) for r in mapping.rules]
    return data


def mapping_from_dict(data: Any) -> SemanticMapping:
    _keys(data, _MAPPING_KEYS, "mapping")
    namespaces = data["namespaces"]
    if not isinstance(namespaces, dict):
        raise MappingError("mapping.namespaces: expected an object")
    if not isinstance(data["rules"], list):
        raise MappingError("mapping.rules: expected a list")
    return SemanticMapping(
        id=_str(data["id"], "mapping.id"),
        version=_str(data["version"], "mapping.version"),
        namespaces=namespaces,
        rules=tuple(_rule_from_dict(r, i) for i, r in enumerate(data["rules"])),
        base=_str(data["base"], "mapping.base") if "base" in data else None,
    )


def load_mapping(path: str | Path) -> SemanticMapping:
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MappingError(f"{path}: cannot read mapping ({exc})") from exc
    return mapping_from_dict(data)


def dump_mapping(mapping: SemanticMapping) -> str:
    return json.dumps(mapping_to_dict(mapping), indent=2, ensure_ascii=False) + "\n"


def save_mapping(mapping: SemanticMapping, path: str | Path) -> None:
    Path(path).write_text(dump_mapping(mapping), encoding="utf-8")


def _rule_to_dict(rule: MappingRule) -> dict[str, Any]:
    subject: dict[str, Any] = {"source": rule.subject.source}
    if rule.subject.attribute is not None:
        subject["attribute"] = rule.subject.attribute
    return {
        "id": rule.id,
        "element": rule.element,
        "subject": subject,
        "types": list(rule.types),
        "properties": [_property_to_dict(p) for p in rule.properties],
    } | ({"match": {"attribute": rule.match.attribute, "equals": rule.match.equals}}
         if rule.match is not None else {})


def _property_to_dict(p: PropertyRule) -> dict[str, Any]:
    data: dict[str, Any] = {"predicate": p.predicate, "source": p.source}
    if p.attribute is not None:
        data["attribute"] = p.attribute
    if p.term != "literal":
        data["term"] = p.term
    if p.datatype is not None:
        data["datatype"] = p.datatype
    if p.value is not None:
        data["value"] = p.value
    if p.inverse:
        data["inverse"] = True
    if p.targets:
        data["targets"] = list(p.targets)
    if p.fallback is not None:
        data["fallback"] = p.fallback
    if p.contained is not None:
        data["contained"] = p.contained
    return data


def _rule_from_dict(data: Any, index: int) -> MappingRule:
    where = f"mapping.rules[{index}]"
    _keys(data, _RULE_KEYS, where)
    subject = data["subject"]
    _keys(subject, _SUBJECT_KEYS, f"{where}.subject")
    types = data.get("types", [])
    if not isinstance(types, list):
        raise MappingError(f"{where}.types: expected a list")
    props = data.get("properties", [])
    if not isinstance(props, list):
        raise MappingError(f"{where}.properties: expected a list")
    return MappingRule(
        id=_str(data["id"], f"{where}.id"),
        element=_str(data["element"], f"{where}.element"),
        subject=SubjectRule(
            source=_str(subject["source"], f"{where}.subject.source"),
            attribute=subject.get("attribute"),
        ),
        types=tuple(_str(t, f"{where}.types") for t in types),
        properties=tuple(_property_from_dict(p, f"{where}.properties[{i}]")
                         for i, p in enumerate(props)),
        match=_match_from_dict(data["match"], f"{where}.match") if "match" in data else None,
    )


def _match_from_dict(data: Any, where: str) -> AttributeMatch:
    """Only exact matching is supported: {"attribute": ..., "equals": ...}."""
    if not isinstance(data, dict):
        raise MappingError(f"{where}: expected an object with 'attribute' and 'equals'")
    unknown = set(data) - _MATCH_KEYS
    if unknown:
        raise MappingError(
            f"{where}: unsupported key(s) {sorted(unknown)}; only exact matching is "
            "supported, written as {\"attribute\": \"type\", \"equals\": \"person\"}")
    missing = _MATCH_KEYS - set(data)
    if missing:
        raise MappingError(f"{where}: missing key(s) {sorted(missing)}")
    return AttributeMatch(_str(data["attribute"], f"{where}.attribute"),
                          _str(data["equals"], f"{where}.equals"))


def _property_from_dict(data: Any, where: str) -> PropertyRule:
    _keys(data, _PROPERTY_KEYS, where)
    return PropertyRule(
        predicate=_str(data["predicate"], f"{where}.predicate"),
        source=_str(data["source"], f"{where}.source"),
        attribute=data.get("attribute"),
        term=_str(data.get("term", "literal"), f"{where}.term"),
        datatype=_str(data["datatype"], f"{where}.datatype") if "datatype" in data else None,
        value=_str(data["value"], f"{where}.value") if "value" in data else None,
        inverse=_bool(data.get("inverse", False), f"{where}.inverse"),
        targets=tuple(_str(t, f"{where}.targets") for t in _list(data.get("targets", []), f"{where}.targets")),
        fallback=_str(data["fallback"], f"{where}.fallback") if "fallback" in data else None,
        contained=_str(data["contained"], f"{where}.contained") if "contained" in data else None,
    )


def _bool(value: Any, where: str) -> bool:
    if not isinstance(value, bool):
        raise MappingError(f"{where}: expected true or false")
    return value


def _list(value: Any, where: str) -> list:
    if not isinstance(value, list):
        raise MappingError(f"{where}: expected a list")
    return value


def _keys(data: Any, spec: tuple[set[str], set[str]], where: str) -> None:
    required, optional = spec
    if not isinstance(data, dict):
        raise MappingError(f"{where}: expected an object")
    missing = required - data.keys()
    unknown = data.keys() - required - optional
    if missing or unknown:
        raise MappingError(
            f"{where}: missing keys {sorted(missing)}, unknown keys {sorted(unknown)}"
        )


def _str(value: Any, where: str) -> str:
    if not isinstance(value, str):
        raise MappingError(f"{where}: expected a string")
    return value
