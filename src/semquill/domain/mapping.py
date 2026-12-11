"""Declarative TEI -> RDF semantic mapping (the model behind the visual editor).

Intentionally small; this is not a general mapping language:

* a rule selects TEI elements by local name (always in the TEI namespace),
  optionally restricted by one exact attribute condition (``@attr = value``);
  every matching rule applies (no "first match" or "most specific" wins);
* its subject IRI comes from an attribute value or from the element's xml:id;
* it asserts zero or more ``rdf:type`` classes;
* each property takes its value from the element's text, one attribute, or a
  constant declared in the rule, as a literal (optionally typed) or as an IRI.
  A constant is stated once per selected element: it is mapping knowledge
  (e.g. every sale has the type ``ex:Sale``), traced to the element that
  triggered the rule.
* a ``regularised`` property takes the regularised form the selected element carries
  (TEI ``<choice><orig/><reg/></choice>``, entered by the researcher); with
  ``fallback="text"`` it takes the element's text when there is none, otherwise it
  yields nothing. The ``text`` source is always the passage as written (``<reg>``
  text excluded).
* a ``text`` or ``attribute`` property may read, instead of the selected element,
  the elements named ``contained`` inside it (any depth, in document order; each
  yields a value), e.g. ``num/@value`` inside a price: a value stated by a
  sub-passage of the selected element. Only a TEI element name, never a path.
* a ``reference`` property reads pointers (``#xml:id``) to other elements of
  the document from one attribute (e.g. ``@corresp``) and takes as object the
  RDF resource the same mapping assigns to each target element: a relation
  between two annotated resources. Optional ``targets`` restricts the
  target elements; ``inverse`` emits (object, predicate, subject).

Classes, predicates and datatypes are CURIEs whose prefixes must be declared
in the mapping's own namespaces; there are no implicit prefixes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Mapping

_NCNAME = re.compile(r"^[A-Za-z_][\w.\-]*$")
_PREFIX = re.compile(r"^[A-Za-z_][\w.\-]*$|^$")
# Absolute IRIs must be hierarchical (scheme://...) or URNs, so that a CURIE
# with an undeclared prefix ("foaf:name") can never pass as an IRI.
_SCHEME = re.compile(r"^(?:[A-Za-z][A-Za-z0-9+.\-]*://|urn:)", re.IGNORECASE)
_IRI_FORBIDDEN = re.compile(r'[\s<>"{}|\\^`]')

SUBJECT_SOURCES = ("attribute", "xml_id")
VALUE_SOURCES = ("text", "attribute", "constant", "reference", "regularised")
FALLBACKS = ("text",)  # what a regularised property may fall back to
TERM_KINDS = ("literal", "iri")


class MappingError(ValueError):
    """A mapping definition is invalid."""


def is_absolute_iri(value: str) -> bool:
    return bool(value) and bool(_SCHEME.match(value)) and not _IRI_FORBIDDEN.search(value)


@dataclass(frozen=True, slots=True)
class SubjectRule:
    source: str  # "attribute" | "xml_id"
    attribute: str | None = None

    def __post_init__(self) -> None:
        if self.source not in SUBJECT_SOURCES:
            raise MappingError(f"unsupported subject source {self.source!r}")
        _check_attribute(self.source, self.attribute, "subject")


@dataclass(frozen=True, slots=True)
class PropertyRule:
    predicate: str  # CURIE
    source: str  # "text" | "attribute"
    attribute: str | None = None
    term: str = "literal"  # "literal" | "iri"
    datatype: str | None = None  # CURIE, literals only
    value: str | None = None  # the constant, for source "constant" only
    inverse: bool = False  # reference only: emit (object, predicate, subject)
    targets: tuple[str, ...] = ()  # reference only: allowed TEI element names of targets
    fallback: str | None = None  # regularised only: "text" when there is no regularised form
    contained: str | None = None  # text/attribute only: read the contained elements so named

    def __post_init__(self) -> None:
        object.__setattr__(self, "targets", tuple(self.targets))
        if self.source not in VALUE_SOURCES:
            raise MappingError(f"unsupported value source {self.source!r}")
        if self.fallback is not None and (self.source != "regularised"
                                          or self.fallback not in FALLBACKS):
            raise MappingError(f"property {self.predicate!r}: 'fallback' only applies to the "
                               f"regularised source and must be one of {', '.join(FALLBACKS)}")
        if self.contained is not None:
            if self.source not in ("text", "attribute"):
                raise MappingError(f"property {self.predicate!r}: 'contained' only applies to "
                                   "the text and attribute sources")
            if not isinstance(self.contained, str) or not _NCNAME.match(self.contained):
                raise MappingError(f"property {self.predicate!r}: invalid contained element "
                                   f"{self.contained!r}")
        _check_attribute(self.source, self.attribute, f"property {self.predicate!r}")
        if self.source == "reference":
            if self.term != "iri":
                raise MappingError(f"property {self.predicate!r}: a reference yields an IRI; "
                                   "set term to 'iri'")
            for name in self.targets:
                if not isinstance(name, str) or not _NCNAME.match(name):
                    raise MappingError(f"property {self.predicate!r}: invalid target element {name!r}")
        elif self.inverse or self.targets:
            raise MappingError(f"property {self.predicate!r}: 'inverse' and 'targets' only apply "
                               "to the reference source")
        if not isinstance(self.inverse, bool):
            raise MappingError(f"property {self.predicate!r}: 'inverse' must be true or false")
        if self.source == "constant":
            if not isinstance(self.value, str) or not self.value.strip():
                raise MappingError(f"property {self.predicate!r}: a constant needs a non-empty value")
        elif self.value is not None:
            raise MappingError(f"property {self.predicate!r}: 'value' only applies to the constant source")
        if self.term not in TERM_KINDS:
            raise MappingError(f"unsupported term kind {self.term!r}")
        if self.datatype is not None and self.term != "literal":
            raise MappingError(f"property {self.predicate!r}: datatype requires a literal")


@dataclass(frozen=True, slots=True)
class AttributeMatch:
    """Exact attribute condition: the element's ``@attribute`` equals ``equals``.

    The only supported operator; no patterns, XPath or expressions."""

    attribute: str
    equals: str

    def __post_init__(self) -> None:
        if not isinstance(self.attribute, str) or not _NCNAME.match(self.attribute):
            raise MappingError(f"selector: {self.attribute!r} is not a valid attribute name")
        if self.attribute == "id":
            raise MappingError("selector: xml:id cannot be used as a selector")
        if not isinstance(self.equals, str) or not self.equals:
            raise MappingError(f"selector @{self.attribute}: the value to match is empty")

    def matches(self, element) -> bool:
        return element.get(self.attribute) == self.equals


@dataclass(frozen=True, slots=True)
class MappingRule:
    id: str
    element: str  # TEI element local name
    subject: SubjectRule
    types: tuple[str, ...] = ()
    properties: tuple[PropertyRule, ...] = ()
    match: AttributeMatch | None = None  # optional exact attribute condition

    @property
    def selector(self) -> str:
        """Human-readable selector, e.g. ``rs[@type="person"]``."""
        if self.match is None:
            return self.element
        return f'{self.element}[@{self.match.attribute}="{self.match.equals}"]'

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not self.id:
            raise MappingError("rule id must be a non-empty string")
        if not isinstance(self.element, str) or not _NCNAME.match(self.element):
            raise MappingError(f"rule {self.id!r}: invalid TEI element name {self.element!r}")
        if not self.types and not self.properties:
            raise MappingError(f"rule {self.id!r}: needs at least one type or property")


@dataclass(frozen=True, slots=True)
class AttributeUse:
    """How one mapping rule uses a TEI attribute (read-only description)."""

    rule_id: str
    role: str  # "subject" (IRI of the generated resource) | "property" | "selector"
    predicate: str | None = None  # CURIE for property uses; matched value for selectors
    term: str | None = None  # "literal" | "iri", for property uses
    datatype: str | None = None


@dataclass(frozen=True, slots=True)
class SemanticMapping:
    id: str
    version: str
    namespaces: Mapping[str, str]
    rules: tuple[MappingRule, ...] = ()
    base: str | None = None  # IRI prefix for "#frag" values and xml_id subjects

    def __post_init__(self) -> None:
        object.__setattr__(self, "namespaces", MappingProxyType(dict(self.namespaces)))
        for prefix, iri in self.namespaces.items():
            if not isinstance(prefix, str) or not _PREFIX.match(prefix):
                raise MappingError(f"invalid namespace prefix {prefix!r}")
            if not isinstance(iri, str) or not is_absolute_iri(iri):
                raise MappingError(f"namespace {prefix!r}: {iri!r} is not an absolute IRI")
        if self.base is not None and not is_absolute_iri(self.base):
            raise MappingError(f"base {self.base!r} is not an absolute IRI")
        ids = [r.id for r in self.rules]
        if len(ids) != len(set(ids)):
            raise MappingError(f"mapping {self.id!r}: duplicate rule id")
        for rule in self.rules:
            for curie in (*rule.types, *(p.predicate for p in rule.properties),
                          *(p.datatype for p in rule.properties if p.datatype)):
                self.expand(curie)
            if rule.subject.source == "xml_id" and self.base is None:
                raise MappingError(f"rule {rule.id!r}: xml_id subjects require a base IRI")
            for p in rule.properties:  # constant IRIs must resolve now, not at execution
                if p.source == "constant" and p.term == "iri":
                    try:
                        self.resolve_iri(p.value.strip())
                    except MappingError as exc:
                        raise MappingError(f"rule {rule.id!r}, property {p.predicate!r}: {exc}") from exc

    def expand(self, curie: str) -> str:
        """Expand ``prefix:local`` using only this mapping's namespaces."""
        if not isinstance(curie, str) or ":" not in curie:
            raise MappingError(f"{curie!r} is not a CURIE (prefix:local)")
        prefix, local = curie.split(":", 1)
        if prefix not in self.namespaces:
            raise MappingError(f"unknown prefix {prefix!r} in {curie!r}")
        iri = self.namespaces[prefix] + local
        if not is_absolute_iri(iri):
            raise MappingError(f"{curie!r} does not expand to a valid IRI")
        return iri

    def resolve_iri(self, value: str) -> str:
        """Turn a TEI value into an IRI.

        In order: ``#frag`` -> base + frag; an absolute IRI (``scheme://...``
        or ``urn:...``) -> itself; ``prefix:local`` -> expansion, failing if the
        prefix is undeclared. Anything else fails.
        """
        if value.startswith("#"):
            if self.base is None:
                raise MappingError(f"{value!r} is a fragment but the mapping has no base IRI")
            if len(value) == 1:
                raise MappingError("empty fragment '#'")
            iri = self.base + value[1:]
        elif is_absolute_iri(value):
            iri = value
        elif ":" in value:
            iri = self.expand(value)
        else:
            iri = value
        if not is_absolute_iri(iri):
            raise MappingError(f"{value!r} does not resolve to an absolute IRI")
        return iri

    def attribute_uses(self, element: str, attribute: str) -> tuple[AttributeUse, ...]:
        """Every use the rules for TEI ``element`` make of ``@attribute``."""
        uses: list[AttributeUse] = []
        for r in self.rules:
            if r.element != element:
                continue
            if r.match is not None and r.match.attribute == attribute:
                uses.append(AttributeUse(r.id, "selector", r.match.equals))
            if r.subject.source == "attribute" and r.subject.attribute == attribute:
                uses.append(AttributeUse(r.id, "subject"))
            for p in r.properties:
                if (p.source in ("attribute", "reference") and p.attribute == attribute
                        and p.contained is None):
                    uses.append(AttributeUse(r.id, "property", p.predicate, p.term, p.datatype))
        for r in self.rules:  # attributes of elements read from inside another element
            for p in r.properties:
                if (p.contained == element and p.source == "attribute"
                        and p.attribute == attribute):
                    uses.append(AttributeUse(r.id, "property", p.predicate, p.term, p.datatype))
        return tuple(uses)

    def rule(self, rule_id: str) -> MappingRule:
        for r in self.rules:
            if r.id == rule_id:
                return r
        raise MappingError(f"rule {rule_id!r} not defined by mapping {self.id!r}")

    # Editing (FR-MAP-09/10): mappings are immutable values; edits return new ones.
    def with_rule(self, rule: MappingRule) -> SemanticMapping:
        """Add ``rule``, or replace the rule with the same id in place."""
        rules = list(self.rules)
        for i, r in enumerate(rules):
            if r.id == rule.id:
                rules[i] = rule
                break
        else:
            rules.append(rule)
        return replace(self, rules=tuple(rules))

    def without_rule(self, rule_id: str) -> SemanticMapping:
        self.rule(rule_id)
        return replace(self, rules=tuple(r for r in self.rules if r.id != rule_id))

    def with_namespace(self, prefix: str, iri: str) -> SemanticMapping:
        return replace(self, namespaces={**self.namespaces, prefix: iri})


def _check_attribute(source: str, attribute: str | None, where: str) -> None:
    if source in ("attribute", "reference"):
        if not isinstance(attribute, str) or not _NCNAME.match(attribute):
            raise MappingError(f"{where}: attribute source needs a valid attribute name")
    elif attribute is not None:
        raise MappingError(f"{where}: 'attribute' only applies to the attribute source")
