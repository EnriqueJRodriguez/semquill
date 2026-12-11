"""Stand-off annotations over source blocks."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Mapping

from semquill.domain.profile import ProfileError, TEIProfile
from semquill.domain.source import SourceDocument


_NCNAME = re.compile(r"^[A-Za-z_][\w.\-]*$")


class AnnotationError(ValueError):
    """An annotation operation would violate a domain invariant."""


@dataclass(frozen=True, slots=True)
class Target:
    block_id: str
    start: int
    end: int

    def contains(self, other: Target) -> bool:
        return (
            self.block_id == other.block_id
            and self.start <= other.start
            and other.end <= self.end
        )

    def crosses(self, other: Target) -> bool:
        """True if the spans overlap without one containing the other."""
        if self.block_id != other.block_id:
            return False
        overlap = self.start < other.end and other.start < self.end
        return overlap and not (self.contains(other) or other.contains(self))


def new_annotation_id() -> str:
    """A persistent, globally unique id that is also a valid XML NCName."""
    return f"ann-{uuid.uuid4().hex}"


@dataclass(frozen=True, slots=True)
class Annotation:
    id: str
    target: Target
    type: str
    properties: Mapping[str, str] = field(default_factory=dict)
    profile_rule_id: str | None = None
    # A regularised form of the passage, entered by the researcher (TEI <reg> in a
    # <choice> with the passage as written, <orig>). Only for types whose profile rule
    # allows it (contract 4). It never replaces the passage and is not an identifier.
    regularised: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "properties", MappingProxyType(dict(self.properties)))

    def annotated_text(self, source: SourceDocument) -> str:
        return source.block(self.target.block_id).text[self.target.start : self.target.end]


class AnnotationSet:
    """Mutable collection of annotations over one immutable source document.

    Enforces: targets lie inside an existing block, spans are non-empty and
    ids are unique and never reassigned. Spans may cross: the semantic
    model does not refuse an annotation because inline XML cannot nest it; the
    TEI generator places crossing passages in a stand-off list delimited by
    anchors, and the export report says whether the profile's schema accepts it.
    Ids must be valid NCNames (they become TEI ``xml:id`` values).
    With a profile, types and properties must conform to it and
    ``profile_rule_id`` is set from the matching rule; an explicit
    ``profile_rule_id`` that disagrees with the profile is rejected.
    """

    def __init__(self, source: SourceDocument, profile: TEIProfile | None = None) -> None:
        self._source = source
        self._profile = profile
        self._items: dict[str, Annotation] = {}

    @property
    def source(self) -> SourceDocument:
        return self._source

    def __iter__(self):
        return iter(self._items.values())

    def __len__(self) -> int:
        return len(self._items)

    def __contains__(self, annotation_id: object) -> bool:
        return annotation_id in self._items

    def get(self, annotation_id: str) -> Annotation:
        try:
            return self._items[annotation_id]
        except KeyError:
            raise AnnotationError(f"unknown annotation {annotation_id!r}") from None

    def in_block(self, block_id: str) -> list[Annotation]:
        return [a for a in self._items.values() if a.target.block_id == block_id]

    def at(self, block_id: str, offset: int) -> list[Annotation]:
        """Annotations covering a source position, outermost first."""
        hits = [
            a
            for a in self.in_block(block_id)
            if a.target.start <= offset < a.target.end
        ]
        return sorted(hits, key=lambda a: (a.target.start, -a.target.end, a.id))

    def add(self, annotation: Annotation) -> Annotation:
        if annotation.id in self._items:
            raise AnnotationError(f"duplicate annotation id {annotation.id!r}")
        annotation = self._conform(annotation)
        self._check(annotation, ignore_id=None)
        self._items[annotation.id] = annotation
        return annotation

    def create(
        self,
        target: Target,
        type: str,
        properties: Mapping[str, str] | None = None,
        profile_rule_id: str | None = None,
        regularised: str | None = None,
    ) -> Annotation:
        return self.add(
            Annotation(new_annotation_id(), target, type, properties or {}, profile_rule_id,
                       regularised)
        )

    def modify(self, annotation_id: str, **changes) -> Annotation:
        """Replace fields of an annotation. The id is persistent and cannot change."""
        if "id" in changes:
            raise AnnotationError("annotation ids are persistent and cannot be changed")
        if "type" in changes and "profile_rule_id" not in changes:
            changes["profile_rule_id"] = None  # re-derived from the new type
        updated = self._conform(replace(self.get(annotation_id), **changes))
        self._check(updated, ignore_id=annotation_id)
        self._items[annotation_id] = updated
        return updated

    def delete(self, annotation_id: str) -> Annotation:
        annotation = self.get(annotation_id)
        del self._items[annotation_id]
        return annotation

    def _conform(self, annotation: Annotation) -> Annotation:
        if self._profile is None:
            return annotation
        try:
            rule = self._profile.rule_for_type(annotation.type)
        except ProfileError as exc:
            raise AnnotationError(str(exc)) from None
        if annotation.profile_rule_id not in (None, rule.id):
            raise AnnotationError(
                f"annotation {annotation.id!r}: rule {annotation.profile_rule_id!r} does not "
                f"match profile rule {rule.id!r} for type {annotation.type!r}"
            )
        problems = rule.check_properties(annotation.properties)
        if problems:
            raise AnnotationError("; ".join(problems))
        if annotation.regularised is not None and not rule.regularised:
            raise AnnotationError(f"annotation type {annotation.type!r} cannot carry a "
                                  "regularised form (the profile does not allow it)")
        return replace(annotation, profile_rule_id=rule.id)

    def _check(self, annotation: Annotation, ignore_id: str | None) -> None:
        if not isinstance(annotation.id, str) or not _NCNAME.match(annotation.id):
            raise AnnotationError(f"annotation id {annotation.id!r} is not a valid xml:id")
        reg = annotation.regularised
        if reg is not None and (not isinstance(reg, str) or not reg.strip()
                                or reg != reg.strip()):
            raise AnnotationError("a regularised form must be non-empty text without leading "
                                  "or trailing spaces")
        t = annotation.target
        try:
            block = self._source.block(t.block_id)
        except KeyError:
            raise AnnotationError(f"unknown block {t.block_id!r}") from None
        if not (0 <= t.start < t.end <= len(block.text)):
            raise AnnotationError(
                f"span [{t.start}:{t.end}] is empty or outside block {t.block_id!r}"
            )

    def crossing(self) -> list[tuple[str, str]]:
        """Pairs of annotation ids whose spans cross (overlap without nesting)."""
        out = []
        by_block: dict[str, list[Annotation]] = {}
        for a in self._items.values():
            by_block.setdefault(a.target.block_id, []).append(a)
        for anns in by_block.values():
            for i, a in enumerate(anns):
                out += [tuple(sorted((a.id, b.id))) for b in anns[i + 1:]
                        if a.target.crosses(b.target)]
        return sorted(out)


# --- entity register --------------------------------------------------------------
def new_record_id() -> str:
    """Id of an entity register entry; also its TEI ``xml:id``."""
    return f"ent-{uuid.uuid4().hex}"


@dataclass(frozen=True, slots=True)
class EntityRecord:
    """An entry of the entity register: an entity stated without a passage.

    Used for an entity that has no mention in the source (a reconstructed event,
    a transaction…) — only for types the profile allows to exist without mention —
    or to give an entity with mentions a visible name of its own. ``label`` is the
    visible name entered by the researcher, never a transcription. ``properties``
    are the type's TEI attributes (e.g. the identity attribute). No passage is
    invented: the entry has no target."""

    id: str
    type: str
    label: str
    properties: Mapping[str, str] = field(default_factory=dict)
    profile_rule_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "properties", MappingProxyType(dict(self.properties)))


class EntityRegister:
    """Mutable collection of register entries, checked against the profile."""

    def __init__(self, profile: TEIProfile | None = None) -> None:
        self._profile = profile
        self._items: dict[str, EntityRecord] = {}

    def __iter__(self):
        return iter(self._items.values())

    def __len__(self) -> int:
        return len(self._items)

    def __contains__(self, record_id: object) -> bool:
        return record_id in self._items

    def get(self, record_id: str) -> EntityRecord:
        try:
            return self._items[record_id]
        except KeyError:
            raise AnnotationError(f"unknown entity register entry {record_id!r}") from None

    def add(self, record: EntityRecord) -> EntityRecord:
        if record.id in self._items:
            raise AnnotationError(f"duplicate entity register entry {record.id!r}")
        record = self._conform(record)
        self._items[record.id] = record
        return record

    def modify(self, record_id: str, **changes) -> EntityRecord:
        if "id" in changes:
            raise AnnotationError("register ids are persistent and cannot be changed")
        if "type" in changes and "profile_rule_id" not in changes:
            changes["profile_rule_id"] = None
        updated = self._conform(replace(self.get(record_id), **changes))
        self._items[record_id] = updated
        return updated

    def delete(self, record_id: str) -> EntityRecord:
        record = self.get(record_id)
        del self._items[record_id]
        return record

    def _conform(self, record: EntityRecord) -> EntityRecord:
        if not isinstance(record.id, str) or not _NCNAME.match(record.id):
            raise AnnotationError(f"register id {record.id!r} is not a valid xml:id")
        if not isinstance(record.label, str) or not record.label.strip()                 or record.label != record.label.strip():
            raise AnnotationError("an entity needs a visible name (without leading or "
                                  "trailing spaces)")
        if self._profile is None:
            return record
        try:
            rule = self._profile.rule_for_type(record.type)
        except ProfileError as exc:
            raise AnnotationError(str(exc)) from None
        if rule.category != "entity":
            raise AnnotationError(f"type {record.type!r} is not an entity type of the profile; "
                                  "only entities can be entered in the register")
        if record.profile_rule_id not in (None, rule.id):
            raise AnnotationError(f"register entry {record.id!r}: rule "
                                  f"{record.profile_rule_id!r} does not match {rule.id!r}")
        problems = rule.check_properties(record.properties)
        if problems:
            raise AnnotationError("; ".join(problems))
        return replace(record, profile_rule_id=rule.id)
