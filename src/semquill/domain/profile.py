"""Declarative TEI profile: annotation types -> TEI elements and attributes."""

from __future__ import annotations

import datetime
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

_NCNAME = re.compile(r"^[A-Za-z_][\w.\-]*$")

# Construction mechanisms the TEI generator implements. "inline-span": a
# contiguous, non-empty span of source text wrapped in one element carrying the
# annotation's properties as attributes (see docs/tei-profile-capabilities.md).
INLINE_SPAN = "inline-span"
CONSTRUCTIONS = (INLINE_SPAN,)


class ProfileError(ValueError):
    """A profile definition, or an annotation checked against it, is invalid."""


# --- annotation contract: what each annotation type is -----------------------------
# A profile that declares ``annotation_contract`` gives every type a category; a
# profile without it is a legacy profile whose types are unclassified. Categories
# are never derived from labels, TEI elements, RDF rules or attribute names.
ENTITY, PROPERTY, RELATION, MARKUP = "entity", "property", "relation", "markup"
CATEGORIES = (ENTITY, PROPERTY, RELATION, MARKUP)
# Version 2 adds ``without_mention`` on entity types: entities of the type may be
# created without a passage of the source (e.g. a reconstructed event).
# Version 3 adds ``values`` on entity types: attributes of the entity's own
# element holding values entered by the researcher (e.g. a date's normalised value,
# TEI ``date/@when``), and the datatype ``iso-date``.
# Version 4 adds ``regularised`` on entity and property types: the researcher may state
# a regularised form of a passage (TEI ``<choice><orig/><reg/></choice>``), kept apart
# from the passage as written and from the entity identifier.
CONTRACT_VERSIONS = (1, 2, 3, 4)
DEFAULT_IDENTIFIER_TEMPLATE = "#{type}-{n}"
VALUE_SOURCES = ("text", "attribute")
DATATYPES = ("string", "integer", "decimal", "date", "iso-date", "boolean", "iri", "token")

_DATATYPE_PATTERNS = {
    "integer": re.compile(r"^[+-]?\d+$"),
    "decimal": re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)$"),
    # xsd:date, gYear, gYearMonth or dateTime (as the TEI @when datatypes)
    "date": re.compile(r"^-?\d{4}(-\d{2}(-\d{2}(T\d{2}:\d{2}(:\d{2}(\.\d+)?)?"
                       r"(Z|[+-]\d{2}:\d{2})?)?)?)?$"),
    # a complete calendar date YYYY-MM-DD (checked as a real date below)
    "iso-date": re.compile(r"^\d{4}-\d{2}-\d{2}$"),
    "boolean": re.compile(r"^(true|false|1|0)$"),
    "iri": re.compile(r"^(#[^\s#]+|[A-Za-z][A-Za-z0-9+.\-]*:[^\s]+)$"),
    "token": re.compile(r"^\S+$"),
}


def datatype_problem(datatype: str | None, value: str) -> str | None:
    """Why ``value`` is not a valid ``datatype`` value (None if it is)."""
    if datatype in (None, "string"):
        return None
    pattern = _DATATYPE_PATTERNS.get(datatype)
    if pattern is None:
        return f"unknown datatype {datatype!r}"
    examples = {"integer": "1250", "decimal": "12.5", "date": "1250-03-12 or 1250",
                "iso-date": "1348-05-29 (YYYY-MM-DD)", "boolean": "true or false",
                "iri": "#name or https://…", "token": "a single word"}
    if not pattern.match(value):
        return f"{value!r} is not a valid {datatype} (for example {examples[datatype]})"
    if datatype == "iso-date":
        try:
            datetime.date.fromisoformat(value)
        except ValueError:
            return f"{value!r} is not a calendar date (for example {examples[datatype]})"
    return None


@dataclass(frozen=True, slots=True)
class EntityLink:
    """A link an entity mention states to other entities (e.g. a site located at places)."""

    attribute: str
    label: str = ""
    objects: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Semantics:
    """The declared function of an annotation type (profile contract).

    * ``entity``: ``identity`` names the attribute holding the entity identifier
      (``None``: each mention is its own entity, identified by its TEI xml:id);
      ``link`` an optional pointer to other entities.
    * ``property``: ``owner`` holds a copy of the owner's identifier; the value is
      the passage (``value_source="text"``) or ``value_attribute``.
    * ``relation``: ``subject`` holds a copy of the subject's identifier,
      ``object`` points to the object annotations.
    * ``markup``: text markup with no semantic role.

    Allowed owner/subject/object types are annotation types of entities (empty:
    any entity). Their consistency with the profile is checked by
    ``profiles.capabilities.check_profile``.
    """

    category: str
    order: int | None = None
    identity: str | None = None
    link: EntityLink | None = None
    owner: str | None = None
    owners: tuple[str, ...] = ()
    value_source: str = "text"
    value_attribute: str | None = None
    datatype: str = "string"
    max_per_owner: int | None = None
    subject: str | None = None
    object: str | None = None
    subjects: tuple[str, ...] = ()
    objects: tuple[str, ...] = ()
    reflexive: bool = False
    max_objects: int | None = None
    # entity (contract 2): entities of this type may exist without any mention in the
    # source (they are recorded in the entity register, never given a fabricated passage)
    without_mention: bool = False
    # entity (contract 3): attributes of the entity's element holding values entered by
    # the researcher (labels and datatypes from the attribute specs), e.g. ("when",)
    values: tuple[str, ...] = ()
    # entity or property (contract 4): a mention may carry a regularised form of its
    # passage, entered by the researcher (never derived from the text)
    regularised: bool = False

    def __post_init__(self) -> None:
        if self.category not in CATEGORIES:
            raise ProfileError(f"semantics: category {self.category!r} is not one of "
                               f"{', '.join(CATEGORIES)}")
        if self.datatype not in DATATYPES:
            raise ProfileError(f"semantics: datatype {self.datatype!r} is not one of "
                               f"{', '.join(DATATYPES)}")
        if self.value_source not in VALUE_SOURCES:
            raise ProfileError(f"semantics: value source {self.value_source!r} is not one of "
                               f"{', '.join(VALUE_SOURCES)}")
        if self.category == PROPERTY:
            if not self.owner:
                raise ProfileError("semantics: a property needs an 'owner' attribute")
            if self.value_source == "attribute" and not self.value_attribute:
                raise ProfileError("semantics: a value read from an attribute needs its name")
        if self.category == RELATION and not (self.subject and self.object):
            raise ProfileError("semantics: a relation needs 'subject' and 'object' attributes")
        if self.without_mention and self.category != ENTITY:
            raise ProfileError("semantics: only entity types can be created without mention")
        if self.values and self.category != ENTITY:
            raise ProfileError("semantics: only entity types declare 'values'")
        if self.regularised and self.category not in (ENTITY, PROPERTY):
            raise ProfileError("semantics: only entity and property types may carry a "
                               "regularised form")
        for key in ("order", "max_per_owner", "max_objects"):
            value = getattr(self, key)
            if value is not None and (not isinstance(value, int) or isinstance(value, bool)
                                      or (key != "order" and value < 1)):
                raise ProfileError(f"semantics: {key!r} must be a positive integer")

    @property
    def attributes(self) -> tuple[str, ...]:
        """Attributes this declaration gives a role (for consistency checks)."""
        names = [self.identity, self.owner, self.subject, self.object,
                 self.value_attribute if self.value_source == "attribute" else None,
                 self.link.attribute if self.link else None, *self.values]
        return tuple(n for n in names if n)


@dataclass(frozen=True, slots=True)
class AttributeSpec:
    name: str
    required: bool = False
    values: tuple[str, ...] | None = None  # closed value list, if any
    # Optional presentation metadata for researchers; no effect on TEI output.
    label: str = ""
    description: str = ""
    # A value fixed by the profile: written on every element of this type by
    # the generator, never entered or changed per annotation. A fixed
    # attribute is not editable, so it cannot also be required or limited to
    # a value list.
    fixed: str | None = None
    # Optional datatype checked when a value is entered (see DATATYPES).
    datatype: str | None = None

    def __post_init__(self) -> None:
        if self.datatype is not None and self.datatype not in DATATYPES:
            raise ProfileError(f"attribute @{self.name}: datatype {self.datatype!r} is not "
                               f"one of {', '.join(DATATYPES)}")
        if self.fixed is None:
            return
        if not isinstance(self.fixed, str) or not self.fixed.strip():
            raise ProfileError(f"attribute @{self.name}: a fixed value must be non-empty text")
        if self.required or self.values is not None:
            raise ProfileError(f"attribute @{self.name}: a fixed value cannot also be "
                               "required or limited to a value list (it is not editable)")

    @property
    def display_label(self) -> str:
        """Human-readable name, falling back to the TEI attribute name."""
        return self.label or f"TEI attribute: @{self.name}"


@dataclass(frozen=True, slots=True)
class ProfileRule:
    id: str
    annotation_type: str
    element: str
    label: str = ""
    attributes: tuple[AttributeSpec, ...] = ()
    # Optional explanation of what the TEI element marks, for researchers.
    description: str = ""
    construction: str = INLINE_SPAN
    semantics: Semantics | None = None  # declared category (annotation contract)

    @property
    def category(self) -> str | None:
        return self.semantics.category if self.semantics is not None else None

    @property
    def regularised(self) -> bool:
        """May an annotation of this type carry a regularised form (contract 4)?"""
        return self.semantics is not None and self.semantics.regularised

    @property
    def display_label(self) -> str:
        return self.label or self.annotation_type

    @property
    def display_description(self) -> str:
        """The profile's description, or a generic one that infers nothing."""
        return self.description or (
            f"Annotation type “{self.display_label}” defined by the active profile; "
            f"it is encoded as a <{self.element}> element in the TEI document.")

    def __post_init__(self) -> None:
        if self.construction not in CONSTRUCTIONS:
            raise ProfileError(
                f"annotation type {self.annotation_type!r}: construction {self.construction!r} "
                f"is not supported by the TEI generator (supported: {', '.join(CONSTRUCTIONS)})")
        if not _NCNAME.match(self.element):
            raise ProfileError(f"rule {self.id!r}: invalid TEI element name {self.element!r}")
        names = [a.name for a in self.attributes]
        if len(names) != len(set(names)):
            raise ProfileError(f"rule {self.id!r}: duplicate attribute")
        for name in names:
            # xml:id is reserved for traceability and generated by the TEI layer.
            if not _NCNAME.match(name) or name == "id":
                raise ProfileError(f"rule {self.id!r}: attribute name {name!r} not allowed")

    def attribute(self, name: str) -> AttributeSpec | None:
        return next((a for a in self.attributes if a.name == name), None)

    @property
    def fixed_attributes(self) -> dict[str, str]:
        """Attributes the generator writes on every element of this type."""
        return {a.name: a.fixed for a in self.attributes if a.fixed is not None}

    @property
    def editable_attributes(self) -> tuple[AttributeSpec, ...]:
        return tuple(a for a in self.attributes if a.fixed is None)

    def check_properties(self, properties: Mapping[str, str]) -> list[str]:
        """Return human-readable problems; empty if the properties conform."""
        problems = []
        for name, value in properties.items():
            spec = self.attribute(name)
            if spec is None:
                problems.append(f"property {name!r} not allowed for {self.annotation_type!r}")
            elif spec.fixed is not None:
                problems.append(f"property {name!r} is fixed by the profile "
                                f"({name}={spec.fixed!r}) and cannot be set per annotation")
            elif spec.values is not None and value not in spec.values:
                problems.append(f"property {name!r}: {value!r} not in {list(spec.values)}")
            elif value and (why := datatype_problem(spec.datatype, value)) is not None:
                problems.append(f"property {name!r}: {why}")
        for spec in self.attributes:
            if spec.required and not properties.get(spec.name):
                problems.append(f"property {spec.name!r} is required for {self.annotation_type!r}")
        return problems


@dataclass(frozen=True, slots=True)
class TEIProfile:
    id: str
    version: str
    schema_path: Path
    rules: tuple[ProfileRule, ...] = ()
    label: str = ""
    description: str = ""  # optional, for researchers
    # Annotation contract version; None: a legacy profile (no categories).
    contract: int | None = None
    identifier_template: str = DEFAULT_IDENTIFIER_TEMPLATE

    @property
    def display_name(self) -> str:
        return self.label or self.id

    @property
    def categorised(self) -> bool:
        """True if the profile declares the category of its types."""
        return self.contract is not None

    def __post_init__(self) -> None:
        for key in ("id", "annotation_type"):
            values = [getattr(r, key) for r in self.rules]
            if len(values) != len(set(values)):
                raise ProfileError(f"profile {self.id!r}: duplicate rule {key}")
        if self.contract is not None and self.contract not in CONTRACT_VERSIONS:
            raise ProfileError(f"profile {self.id!r}: annotation contract {self.contract!r} is "
                               f"not supported (supported: {CONTRACT_VERSIONS})")
        if self.contract is None and any(r.semantics is not None for r in self.rules):
            raise ProfileError(f"profile {self.id!r}: types declare semantics but the profile "
                               "declares no 'annotation_contract'")
        if (self.contract or 0) < 2 and any(r.semantics is not None and r.semantics.without_mention
                                            for r in self.rules):
            raise ProfileError(f"profile {self.id!r}: 'without_mention' needs annotation "
                               "contract 2")
        if (self.contract or 0) < 3 and any(r.semantics is not None and r.semantics.values
                                            for r in self.rules):
            raise ProfileError(f"profile {self.id!r}: entity 'values' need annotation contract 3")
        if (self.contract or 0) < 4 and any(r.regularised for r in self.rules):
            raise ProfileError(f"profile {self.id!r}: a regularised form needs annotation "
                               "contract 4")
        if "{n}" not in self.identifier_template or any(
                c.isspace() for c in self.identifier_template):
            raise ProfileError(f"profile {self.id!r}: identifier template "
                               f"{self.identifier_template!r} must contain {{n}} and no spaces")

    @property
    def annotation_types(self) -> list[str]:
        return [r.annotation_type for r in self.rules]

    def rule_for_type(self, annotation_type: str) -> ProfileRule:
        for r in self.rules:
            if r.annotation_type == annotation_type:
                return r
        raise ProfileError(
            f"annotation type {annotation_type!r} not defined by profile {self.id!r}"
        )

    def rule(self, rule_id: str) -> ProfileRule:
        for r in self.rules:
            if r.id == rule_id:
                return r
        raise ProfileError(f"rule {rule_id!r} not defined by profile {self.id!r}")
