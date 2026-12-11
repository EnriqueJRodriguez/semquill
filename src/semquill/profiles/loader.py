"""Load TEI profiles from declarative JSON files."""

from __future__ import annotations

import json
from importlib import resources
from pathlib import Path

from semquill.domain.profile import (
    DEFAULT_IDENTIFIER_TEMPLATE,
    INLINE_SPAN,
    AttributeSpec,
    EntityLink,
    ProfileError,
    ProfileRule,
    Semantics,
    TEIProfile,
)

BUILTIN_DIR = Path(str(resources.files("semquill.profiles") / "data"))


def load_profile(path: str | Path) -> TEIProfile:
    """Load a profile JSON file. ``schema`` is resolved relative to the file."""
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        schema = (path.parent / data["schema"]).resolve()
    except (KeyError, TypeError, AttributeError, OSError, json.JSONDecodeError) as exc:
        raise ProfileError(f"{path}: malformed profile ({exc!r})") from exc
    profile = profile_from_dict(data, schema, where=str(path))
    if not schema.is_file():
        raise ProfileError(f"{path}: schema not found: {schema}")
    return profile


def profile_from_dict(data: dict, schema_path: Path, where: str = "profile") -> TEIProfile:
    """Build a profile from its JSON form, with ``schema_path`` already resolved."""
    try:
        return TEIProfile(
            id=data["id"],
            version=str(data["version"]),
            schema_path=schema_path,
            rules=tuple(_rule(r) for r in data["rules"]),
            label=data.get("label", ""),
            description=_text(data, "description"),
            contract=_contract(data),
            identifier_template=_template(data),
        )
    except ProfileError as exc:
        raise ProfileError(f"{where}: {exc}") from exc
    except (KeyError, TypeError, AttributeError) as exc:
        raise ProfileError(f"{where}: malformed profile ({exc!r})") from exc


def builtin_profile(name: str = "minimal") -> TEIProfile:
    return load_profile(BUILTIN_DIR / name / "profile.json")


def profile_to_dict(profile: TEIProfile, schema: str, explicit: bool = False) -> dict:
    """Inverse of :func:`load_profile`; ``schema`` is the path to write as reference.

    With ``explicit`` the construction of every rule is written even when it is
    the default (used for exported packages, which should be self-describing).
    Contract keys are written only for categorised profiles, so legacy profiles
    are stored exactly as before."""
    contract: dict = {}
    if profile.contract is not None:
        contract["annotation_contract"] = profile.contract
        if profile.identifier_template != DEFAULT_IDENTIFIER_TEMPLATE:
            contract["identifiers"] = {"template": profile.identifier_template}
    return contract | {
        "id": profile.id,
        "version": profile.version,
        "label": profile.label,
        **({"description": profile.description} if profile.description else {}),
        "schema": schema,
        "rules": [
            {
                "id": r.id,
                "annotation_type": r.annotation_type,
                "label": r.label,
                "element": r.element,
                "attributes": {a.name: _attribute_to_dict(a) for a in r.attributes},
            }
            | ({"description": r.description} if r.description else {})
            | ({"construction": r.construction}
               if explicit or r.construction != INLINE_SPAN else {})
            | ({"semantics": semantics_to_dict(r.semantics)} if r.semantics else {})
            for r in profile.rules
        ],
    }


def _attribute_to_dict(a: AttributeSpec) -> dict:
    # Optional keys are written only when set, so profiles without
    # descriptive metadata are stored exactly as before.
    out: dict = {"required": a.required}
    if a.values is not None:
        out["values"] = list(a.values)
    if a.label:
        out["label"] = a.label
    if a.description:
        out["description"] = a.description
    if a.fixed is not None:
        out["fixed"] = a.fixed
    if a.datatype is not None:
        out["datatype"] = a.datatype
    return out


def semantics_to_dict(s: Semantics) -> dict:
    """JSON form of a type's semantics: the keys of its category, defaults omitted."""
    out: dict = {"category": s.category}
    if s.order is not None:
        out["order"] = s.order
    if s.category == "entity":
        out["identity"] = s.identity
        if s.without_mention:
            out["without_mention"] = True
        if s.values:
            out["values"] = list(s.values)
        if s.regularised:
            out["regularised"] = True
        if s.link is not None:
            out["link"] = {"attribute": s.link.attribute, "label": s.link.label,
                           "objects": list(s.link.objects)}
    elif s.category == "property":
        out["owner"] = s.owner
        if s.owners:
            out["owners"] = list(s.owners)
        out["value"] = ({"source": "text"} if s.value_source == "text" else
                        {"source": "attribute", "attribute": s.value_attribute})
        if s.datatype != "string":
            out["datatype"] = s.datatype
        if s.max_per_owner is not None:
            out["max_per_owner"] = s.max_per_owner
        if s.regularised:
            out["regularised"] = True
    elif s.category == "relation":
        out["subject"], out["object"] = s.subject, s.object
        if s.subjects:
            out["subjects"] = list(s.subjects)
        if s.objects:
            out["objects"] = list(s.objects)
        if s.reflexive:
            out["reflexive"] = True
        if s.max_objects is not None:
            out["max_objects"] = s.max_objects
    return out


SEMANTICS_KEYS = {
    "entity": {"category", "order", "identity", "link", "without_mention", "values",
               "regularised"},
    "property": {"category", "order", "owner", "owners", "value", "datatype", "max_per_owner",
                 "regularised"},
    "relation": {"category", "order", "subject", "object", "subjects", "objects", "reflexive",
                 "max_objects"},
    "markup": {"category", "order"},
}


def semantics_from_dict(data: dict) -> Semantics:
    """Strict reader of a type's ``semantics`` (unknown keys are refused)."""
    if not isinstance(data, dict):
        raise ProfileError("semantics must be an object")
    category = data.get("category")
    allowed = SEMANTICS_KEYS.get(category)
    if allowed is None:
        raise ProfileError(f"semantics: category {category!r} is not one of "
                           f"{', '.join(SEMANTICS_KEYS)}")
    unknown = set(data) - allowed
    if unknown:
        raise ProfileError(f"semantics of a {category}: unknown key(s) {sorted(unknown)} "
                           f"(allowed: {sorted(allowed)})")
    link = data.get("link")
    if link is not None:
        if (not isinstance(link, dict) or set(link) - {"attribute", "label", "objects"}
                or not isinstance(link.get("attribute"), str)):
            raise ProfileError("semantics: 'link' must be {attribute, label, objects}")
        link = EntityLink(link["attribute"], _text(link, "label"),
                          _list(link.get("objects"), "link.objects"))
    value = data.get("value", {"source": "text"})
    if not isinstance(value, dict) or set(value) - {"source", "attribute"}:
        raise ProfileError("semantics: 'value' must be {source, attribute}")
    return Semantics(
        category=category, order=data.get("order"), identity=data.get("identity"), link=link,
        owner=data.get("owner"), owners=_list(data.get("owners"), "owners"),
        value_source=value.get("source", "text"), value_attribute=value.get("attribute"),
        datatype=data.get("datatype", "string"), max_per_owner=data.get("max_per_owner"),
        subject=data.get("subject"), object=data.get("object"),
        subjects=_list(data.get("subjects"), "subjects"),
        objects=_list(data.get("objects"), "objects"),
        reflexive=_bool(data.get("reflexive", False), "reflexive"),
        max_objects=data.get("max_objects"),
        without_mention=_bool(data.get("without_mention", False), "without_mention"),
        values=_list(data.get("values"), "values"),
        regularised=_bool(data.get("regularised", False), "regularised"))


def _list(value, key: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ProfileError(f"semantics: {key!r} must be a list of annotation types")
    return tuple(value)


def _bool(value, key: str) -> bool:
    if not isinstance(value, bool):
        raise ProfileError(f"semantics: {key!r} must be true or false")
    return value


def _contract(data: dict) -> int | None:
    value = data.get("annotation_contract")
    if value is not None and (not isinstance(value, int) or isinstance(value, bool)):
        raise ProfileError("'annotation_contract' must be an integer version")
    return value


def _template(data: dict) -> str:
    ids = data.get("identifiers")
    if ids is None:
        return DEFAULT_IDENTIFIER_TEMPLATE
    if (not isinstance(ids, dict) or set(ids) - {"template"}
            or not isinstance(ids.get("template", ""), str)):
        raise ProfileError("'identifiers' must be an object with a 'template' text")
    return ids.get("template") or DEFAULT_IDENTIFIER_TEMPLATE


def _text(spec: dict, key: str) -> str:
    value = spec.get(key, "")
    if not isinstance(value, str):
        raise TypeError(f"{key!r} must be a string")
    return value


def _rule(data: dict) -> ProfileRule:
    attributes = tuple(
        AttributeSpec(
            name=name,
            required=bool(spec.get("required", False)),
            values=tuple(spec["values"]) if "values" in spec else None,
            label=_text(spec, "label"),
            description=_text(spec, "description"),
            fixed=_text(spec, "fixed") if "fixed" in spec else None,
            datatype=spec.get("datatype"),
        )
        for name, spec in data.get("attributes", {}).items()
    )
    return ProfileRule(
        id=data["id"],
        annotation_type=data["annotation_type"],
        element=data["element"],
        label=data.get("label", ""),
        attributes=attributes,
        description=_text(data, "description"),
        construction=_text(data, "construction") or INLINE_SPAN,
        semantics=semantics_from_dict(data["semantics"]) if "semantics" in data else None,
    )
