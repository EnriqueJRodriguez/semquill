"""Generic annotation model: entities, properties, relations, evidence and text markup.

The **profile** declares what each annotation type is (annotation
contract); nothing here reads it from labels, TEI elements, the mapping or the
presence of ``@ref``/``@corresp``. A legacy profile (no contract) leaves every
type *unclassified*: usable in the advanced view only.

The model is a reading of the persisted annotations (project format v1); it
adds no representation of its own:

* an **entity mention** is an annotation of an entity type. Its identity
  attribute holds the entity identifier (e.g. ``#person-1``); mentions with the
  same identifier are the same entity. A type without identity attribute makes
  every mention its own entity (identified by its TEI ``xml:id``).
* a **property** holds a *copy* of its owner's identifier; its value is the
  passage or a separate attribute (normalised value), with a declared datatype.
* a **relation** holds a *copy* of the subject's identifier and *points* to the
  object annotations (``#ann-…``); its own passage is its evidence.
* **text markup** has no semantic role.

Renaming an entity therefore rewrites the copies; pointers follow by
themselves. Every assertion is an annotation on a passage, so its evidence is
always kept.

An entity may also have an **entry in the entity register**
(``EntityRecord``): an entity without any mention (only for types the profile
declares ``without_mention``), or the visible name of an entity with mentions.
The entry carries the identity attribute like a mention; relations point to it
(``#ent-…``) when the entity has no mention. No passage is ever invented. Everything here works without Qt and without a mapping; only
:func:`preview` and :func:`relation_predicates` read the mapping.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from rdflib import RDF, URIRef

from semquill.domain.annotation import Annotation, AnnotationError, EntityRecord, Target
from semquill.domain.mapping import MappingError, MappingRule, SemanticMapping, is_absolute_iri
from semquill.domain.profile import (
    ENTITY,
    MARKUP,
    PROPERTY,
    RELATION,
    ProfileRule,
    TEIProfile,
    datatype_problem,
)

UNCLASSIFIED = "unclassified"
KINDS = (ENTITY, PROPERTY, RELATION, MARKUP)
KIND_LABELS = {ENTITY: "Entities", PROPERTY: "Properties", RELATION: "Relations",
               MARKUP: "Text markup", UNCLASSIFIED: "Unclassified"}
KIND_NAMES = {ENTITY: "entity", PROPERTY: "property", RELATION: "relation",
              MARKUP: "text markup", UNCLASSIFIED: "unclassified type"}
NO_MAPPING_MESSAGE = "You can keep annotating. To generate RDF, load a compatible mapping."
ERROR, WARNING = "error", "warning"


class WorkflowError(ValueError):
    """An entity, property or relation operation cannot be carried out."""


# --- what each annotation type is ------------------------------------------------
@dataclass(frozen=True)
class TypeRole:
    """The declared role of an annotation type (from the profile only)."""

    annotation_type: str
    label: str
    element: str
    kind: str  # entity | property | relation | markup | unclassified
    without_mention: bool = False  # entity: may exist without a passage (contract 2)
    values: tuple[str, ...] = ()  # entity: attributes holding entered values (contract 3)
    regularised: bool = False  # entity/property: a mention may carry a regularised form
    # Attribute holding the entity identifier (entity), the owner's identifier
    # (property) or the subject's identifier (relation).
    identity: str | None = None
    # Pointer attribute: the relation's objects, or an entity's link.
    pointer: str | None = None
    allowed: tuple[str, ...] = ()  # owner types (property) / subject types (relation)
    objects: tuple[str, ...] = ()  # object types (relation) / link targets (entity)
    link_label: str = ""
    value_source: str = "text"
    value_attribute: str | None = None
    datatype: str = "string"
    max_per_owner: int | None = None
    reflexive: bool = False
    max_objects: int | None = None
    order: int | None = None
    position: int = 0  # position in the profile (presentation order fallback)

    @property
    def kind_name(self) -> str:
        return KIND_NAMES[self.kind]


def classify(profile: TEIProfile) -> dict[str, TypeRole]:
    """The declared role of every annotation type of the profile."""
    out = {}
    for position, rule in enumerate(profile.rules):
        common = dict(annotation_type=rule.annotation_type, label=rule.display_label,
                      element=rule.element, position=position)
        s = rule.semantics
        if not profile.categorised or s is None:
            out[rule.annotation_type] = TypeRole(kind=UNCLASSIFIED, **common)
        elif s.category == ENTITY:
            out[rule.annotation_type] = TypeRole(
                kind=ENTITY, identity=s.identity, order=s.order,
                without_mention=s.without_mention, values=s.values,
                regularised=s.regularised,
                pointer=s.link.attribute if s.link else None,
                objects=s.link.objects if s.link else (),
                link_label=(s.link.label or "Linked to") if s.link else "", **common)
        elif s.category == PROPERTY:
            out[rule.annotation_type] = TypeRole(
                kind=PROPERTY, identity=s.owner, allowed=s.owners, order=s.order,
                value_source=s.value_source, value_attribute=s.value_attribute,
                datatype=s.datatype, max_per_owner=s.max_per_owner,
                regularised=s.regularised, **common)
        elif s.category == RELATION:
            out[rule.annotation_type] = TypeRole(
                kind=RELATION, identity=s.subject, pointer=s.object, allowed=s.subjects,
                objects=s.objects, reflexive=s.reflexive, max_objects=s.max_objects,
                order=s.order, **common)
        else:
            out[rule.annotation_type] = TypeRole(kind=MARKUP, order=s.order, **common)
    return out


def types_of_kind(roles: dict[str, TypeRole], kind: str | None) -> list[TypeRole]:
    """Roles of one kind (all when ``kind`` is None), in presentation order."""
    chosen = [r for r in roles.values() if kind is None or r.kind == kind]
    return sorted(chosen, key=lambda r: (r.order is None, r.order or 0, r.position))


# --- entities -------------------------------------------------------------------
@dataclass(frozen=True)
class Entity:
    """One conceptual entity: an identifier shared by one or more mentions.

    An entity mention without identifier (identity attribute empty, or a type
    without identity attribute) is an entity of its own: ``identity`` is None,
    ``key`` is the annotation id and it has exactly one mention."""

    key: str
    identity: str | None
    annotation_type: str
    type_label: str
    label: str  # visible name: the register entry's, else the text of the first mention
    mentions: tuple[str, ...]  # annotation ids, in document order
    record: str | None = None  # entity register entry, if any

    @property
    def has_mention(self) -> bool:
        return bool(self.mentions)

    @property
    def anchor(self) -> str:
        """What a pointer to this entity names: its first mention, else its register entry."""
        return self.mentions[0] if self.mentions else (self.record or self.key)

    def holds(self, anchor_id: str) -> bool:
        return anchor_id in self.mentions or anchor_id == self.record

    @property
    def display(self) -> str:
        return f"{self.label} · {self.type_label}" + (f" · {self.identity}"
                                                      if self.identity else "")


def ordered(annotations, source) -> list[Annotation]:
    order = {b.id: i for i, b in enumerate(source.blocks)}
    return sorted(annotations, key=lambda a: (order[a.target.block_id], a.target.start,
                                              -a.target.end, a.id))


def _identity(annotation, role: TypeRole) -> str | None:
    return (annotation.properties.get(role.identity) or None) if role.identity else None


def entities(annotations, source, roles: dict[str, TypeRole],
             records: tuple[EntityRecord, ...] | list = (),
             labels: dict | None = None) -> list[Entity]:
    """Entities in document order of their first mention; entities known only from
    the register (no mention) follow in register order.

    The visible name is the project's label for the entity key, else the register
    entry's name, else the text of the first mention. A register entry is attached to
    an entity with mentions only through a shared identifier; entries of types without
    identity are always entities of their own (never names of a mention)."""
    labels = labels or {}
    found: dict[str, list[Annotation]] = {}
    for a in ordered(annotations, source):
        role = roles.get(a.type)
        if role is None or role.kind != ENTITY:
            continue
        found.setdefault(_identity(a, role) or a.id, []).append(a)
    entries: dict[str, EntityRecord] = {}
    for r in records:
        role = roles.get(r.type)
        if role is not None and role.kind == ENTITY:
            entries.setdefault(_identity(r, role) or r.id, r)
    out = []
    for key, mentions in found.items():
        first = mentions[0]
        role = roles[first.type]
        entry = entries.pop(key, None)
        name = labels.get(key) or (entry.label if entry else first.annotated_text(source))
        out.append(Entity(key, _identity(first, role), first.type, role.label, name,
                          tuple(m.id for m in mentions), entry.id if entry else None))
    for key, entry in entries.items():
        role = roles[entry.type]
        out.append(Entity(key, _identity(entry, role), entry.type, role.label,
                          labels.get(key) or entry.label, (), entry.id))
    return out


def entity_of(annotation: Annotation | EntityRecord, entity_list: list[Entity]) -> Entity | None:
    return next((e for e in entity_list if e.holds(annotation.id)), None)


def entity_at(anchor_id: str, entity_list: list[Entity]) -> Entity | None:
    """The entity a pointer ``#anchor_id`` names (a mention or a register entry)."""
    return next((e for e in entity_list if e.holds(anchor_id)), None)


def entity_by_identity(identity: str, entity_list: list[Entity]) -> Entity | None:
    return next((e for e in entity_list if e.identity == identity), None)


def _allowed(entity: Entity, types: tuple[str, ...]) -> bool:
    return not types or entity.annotation_type in types


def _types_text(types: tuple[str, ...], roles: dict[str, TypeRole]) -> str:
    return ", ".join(roles[t].label if t in roles else t for t in types)


# --- identifiers ----------------------------------------------------------------
_SLUG = re.compile(r"[^A-Za-z0-9_.\-]+")
_FRAGMENT = re.compile(r"^#[A-Za-z0-9_.\-~%]+$")
_CURIE = re.compile(r"^[A-Za-z][\w.\-]*:\S+$")


@dataclass(frozen=True)
class IdentifierPolicy:
    """How new entity identifiers are made (independent of any mapping).

    ``template`` comes from the profile (default ``#{type}-{n}``); ``{type}`` is
    the annotation type and ``{n}`` one more than the highest number already
    used with that pattern. The number never depends on the position of the
    text, and an identifier is never regenerated: once stored in the
    annotation it is persisted with it. A fragment identifier (``#…``) is local
    to the project; a mapping turns it into an IRI with its base namespace."""

    template: str = "#{type}-{n}"

    def new(self, annotation_type: str, used: set[str]) -> str:
        slug = _SLUG.sub("-", annotation_type).strip("-") or "entity"
        pattern = re.compile(re.escape(self.template.replace("{type}", slug))
                             .replace(re.escape("{n}"), r"(\d+)") + "$")
        numbers = [int(m.group(1)) for v in used if (m := pattern.match(v))]
        n = max(numbers, default=0) + 1
        while (value := self.template.replace("{type}", slug).replace("{n}", str(n))) in used:
            n += 1
        return value


def policy_for(profile: TEIProfile) -> IdentifierPolicy:
    return IdentifierPolicy(profile.identifier_template)


def used_identities(annotations, roles: dict[str, TypeRole], records=()) -> set[str]:
    """Every identifier stored by any annotation (mentions, owners, subjects) or entry."""
    out = set()
    for a in tuple(annotations) + tuple(records):
        role = roles.get(a.type)
        if role is not None and (value := _identity(a, role)):
            out.add(value)
    return out


def check_identifier(value: str, mapping: SemanticMapping | None = None) -> str | None:
    """Why ``value`` cannot be an entity identifier (None if it can).

    Without a mapping: a project-local fragment (``#name``), an absolute IRI or
    a CURIE (``prefix:name``, expanded later by the mapping's namespaces). With
    a mapping, it must also resolve to an IRI with it."""
    if not value or value != value.strip() or any(c.isspace() for c in value):
        return "an identifier cannot be empty or contain spaces"
    if not (_FRAGMENT.match(value) or is_absolute_iri(value) or _CURIE.match(value)):
        return ("use a fragment such as “#name” (letters, digits, '-', '_', '.') or an "
                "absolute IRI")
    if mapping is not None:
        try:
            mapping.resolve_iri(value)
        except MappingError as exc:
            return f"it does not resolve to an IRI with the loaded mapping: {exc}"
    return None


def complete_identity(annotation_type: str, properties: dict, annotations,
                      roles: dict[str, TypeRole],
                      policy: IdentifierPolicy = IdentifierPolicy(), records=()) -> dict:
    """Properties of a new entity mention, with an identifier generated if none was given."""
    role = roles.get(annotation_type)
    props = dict(properties)
    if role is None or role.kind != ENTITY or not role.identity or props.get(role.identity):
        return props
    props[role.identity] = policy.new(annotation_type,
                                      used_identities(annotations, roles, records))
    return props


# --- renaming -------------------------------------------------------------------
@dataclass(frozen=True)
class RenamePlan:
    old: str
    new: str
    mentions: tuple[str, ...] = ()
    properties: tuple[str, ...] = ()
    relation_subjects: tuple[str, ...] = ()
    pointing: tuple[str, ...] = ()  # unchanged: relations/links pointing to its mentions
    blockers: tuple[str, ...] = ()
    register: tuple[str, ...] = ()  # entity register entries holding the identifier

    @property
    def changes(self) -> tuple[str, ...]:
        return self.mentions + self.properties + self.relation_subjects

    def summary(self) -> str:
        parts = [f"{len(self.mentions)} mention(s)", f"{len(self.properties)} property(ies)",
                 f"{len(self.relation_subjects)} relation(s) with it as subject"]
        text = (f"“{self.old}” → “{self.new}”: " + ", ".join(parts) + " will be updated. "
                f"{len(self.pointing)} relation(s) with it as object point to its mentions "
                "and follow by themselves.")
        if self.blockers:
            text += " Not possible: " + " ".join(self.blockers)
        return text


def _pointer_ids(annotation: Annotation, attribute: str | None) -> list[str]:
    raw = annotation.properties.get(attribute or "", "") if attribute else ""
    return [t[1:] if t.startswith("#") else t for t in raw.split()]


def plan_rename(old: str, new: str, annotations, roles: dict[str, TypeRole],
                mapping: SemanticMapping | None = None, records=()) -> RenamePlan:
    """What renaming entity ``old`` to ``new`` changes, and why it may be refused."""
    blockers = []
    if (why := check_identifier(new, mapping)) is not None:
        blockers.append(f"“{new}”: {why}.")
    groups = {ENTITY: [], PROPERTY: [], RELATION: []}
    by_identity: dict[str, set[str]] = {}
    register = []
    for r in records:
        role = roles.get(r.type)
        if role is None or role.kind != ENTITY:
            continue
        value = _identity(r, role)
        if value:
            by_identity.setdefault(value, set()).add(role.label)
        if value == old:
            register.append(r.id)
    for a in annotations:
        role = roles.get(a.type)
        if role is None or role.kind not in groups:
            continue
        value = _identity(a, role)
        if role.kind == ENTITY and value:
            by_identity.setdefault(value, set()).add(role.label)
        if value == old:
            groups[role.kind].append(a.id)
    if not groups[ENTITY] and not register:
        blockers.append(f"no entity has the identifier “{old}”.")
    if new == old:
        blockers.append("the new identifier is the same as the current one.")
    elif new in by_identity:
        blockers.append(f"“{new}” is already the identifier of another entity "
                        f"({', '.join(sorted(by_identity[new]))}). To make a mention refer to "
                        "it, link the mention to that entity instead.")
    if mapping is not None:  # vocabulary rules select annotations by their value
        for r in mapping.rules:
            if r.match is not None and r.match.equals == old:
                blockers.append(f"mapping rule “{r.id}” selects annotations whose "
                                f"@{r.match.attribute} is “{old}”; renaming would detach "
                                "them from it.")
    mention_ids = set(groups[ENTITY]) | set(register)
    pointing = [a.id for a in annotations if (role := roles.get(a.type)) is not None
                and role.pointer and mention_ids & set(_pointer_ids(a, role.pointer))]
    return RenamePlan(old, new, tuple(groups[ENTITY]), tuple(groups[PROPERTY]),
                      tuple(groups[RELATION]), tuple(pointing), tuple(blockers),
                      tuple(register))


def rename_entity(project, old: str, new: str) -> RenamePlan:
    """Rename an entity everywhere its identifier is copied, or change nothing."""
    roles = classify(project.profile)
    records = getattr(project, "records", ())
    plan = plan_rename(old, new, project.annotations, roles, project.mapping, records)
    if plan.blockers:
        raise WorkflowError(plan.summary())
    done, entries = [], []
    try:
        for annotation_id in plan.changes:
            a = project.annotation(annotation_id)
            attr = roles[a.type].identity
            project.modify_annotation(annotation_id, properties={**a.properties, attr: new})
            done.append((annotation_id, dict(a.properties)))
        for record_id in plan.register:
            r = project.record(record_id)
            attr = roles[r.type].identity
            project.modify_record(record_id, properties={**r.properties, attr: new})
            entries.append((record_id, dict(r.properties)))
    except AnnotationError as exc:
        for annotation_id, props in reversed(done):  # all or nothing
            project.modify_annotation(annotation_id, properties=props)
        for record_id, props in reversed(entries):
            project.modify_record(record_id, properties=props)
        raise WorkflowError(f"renaming failed and was undone: {exc}") from exc
    labels = getattr(project, "labels", {})
    if old in labels:  # the visible name follows the entity
        project.set_label(new, labels[old])
        project.set_label(old, None)
    return plan


# --- choosing owners, subjects and objects ---------------------------------------------
def owner_candidates(target: Target, annotations, roles: dict[str, TypeRole],
                     entity_list: list[Entity], allowed: tuple[str, ...] = ()) -> list[Entity]:
    """Allowed entities with a mention containing ``target``, innermost first."""
    hits = []
    for a in annotations:
        role = roles.get(a.type)
        if role is not None and role.kind == ENTITY and a.target.contains(target):
            entity = entity_of(a, entity_list)
            if entity is not None and entity.identity and _allowed(entity, allowed):
                hits.append((a.target.end - a.target.start, entity))
    seen, out = set(), []
    for _, entity in sorted(hits, key=lambda h: h[0]):
        if entity.key not in seen:
            seen.add(entity.key)
            out.append(entity)
    return out


def suggest_owner(target: Target | None, annotations, roles, entity_list,
                  allowed: tuple[str, ...] = ()) -> Entity | None:
    """The owner to preselect: only when exactly one allowed entity contains the span."""
    if target is None:
        return None
    found = owner_candidates(target, annotations, roles, entity_list, allowed)
    return found[0] if len(found) == 1 else None


def identified_choices(role: TypeRole, entity_list: list[Entity]) -> list[Entity]:
    """Entities that may be the owner (property) or subject (relation) of ``role``:
    they need an identifier to be copied, and a type the profile allows."""
    return [e for e in entity_list if e.identity and _allowed(e, role.allowed)]


@dataclass(frozen=True)
class ObjectChoice:
    annotation_id: str  # the mention the pointer names
    entity: Entity
    label: str
    allowed: bool
    reason: str = ""


def object_choices(role: TypeRole, entity_list: list[Entity], roles: dict[str, TypeRole],
                   subject: str | None = None) -> list[ObjectChoice]:
    """Entities a relation (or an entity link) of ``role`` may point to.

    Allowed types come from the profile (``objects``); other entities are listed
    as not allowed, with the reason. The pointer names the entity's first mention."""
    out = []
    for entity in entity_list:
        ok, why = True, ""
        if not _allowed(entity, role.objects):
            ok, why = False, (f"“{role.label}” accepts only "
                              f"{_types_text(role.objects, roles)} as object; "
                              f"“{entity.label}” is {entity.type_label}")
        elif subject and entity.identity == subject and not role.reflexive:
            ok, why = False, f"“{role.label}” cannot link an entity to itself"
        out.append(ObjectChoice(entity.anchor, entity, entity.display, ok, why))
    return out


def evidence_span(subject_mentions: list[Annotation], obj: Annotation,
                  annotations) -> Target | None:
    """The smallest span covering a subject mention and the object in one block
    that crosses no annotation (a relation needs a passage as evidence)."""
    best = None
    for m in subject_mentions:
        if m.target.block_id != obj.target.block_id:
            continue
        t = Target(m.target.block_id, min(m.target.start, obj.target.start),
                   max(m.target.end, obj.target.end))
        if any(t.crosses(a.target) for a in annotations):
            continue
        if best is None or (t.end - t.start) < (best.end - best.start):
            best = t
    return best


# --- integrity of the annotation model -----------------------------------------------
@dataclass(frozen=True)
class ModelIssue:
    """A problem of the annotation model itself (not of TEI, RDF or SHACL)."""

    annotation_id: str
    severity: str  # error | warning
    message: str


def value_of(annotation: Annotation, role: TypeRole, source) -> str:
    """The value a property states: its passage or its value attribute."""
    if role.value_source == "attribute":
        return annotation.properties.get(role.value_attribute or "", "")
    return annotation.annotated_text(source)


def problems_of(annotation: Annotation, annotations, source, roles: dict[str, TypeRole],
                entity_list: list[Entity], records=()) -> list[ModelIssue]:
    """Model problems of one annotation, given the others (restrictions, references)."""
    role = roles.get(annotation.type)
    if role is None or role.kind in (MARKUP, UNCLASSIFIED):
        return []
    out: list[ModelIssue] = []

    def issue(message, severity=ERROR):
        out.append(ModelIssue(annotation.id, severity, message))

    by_id = {a.id: a for a in annotations} | {r.id: r for r in records}
    identity = _identity(annotation, role)
    if role.kind == ENTITY:
        if role.identity and not identity:
            issue("this entity mention has no identifier: it cannot be an owner or a subject",
                  WARNING)
        if identity and role.values:
            for name in role.values:
                stated = {a.properties[name] for a in annotations if a.type == annotation.type
                          and _identity(a, role) == identity and a.properties.get(name)}
                if len(stated) > 1:
                    issue(f"the mentions of “{identity}” state different values for @{name}: "
                          f"{', '.join(sorted(stated))}", WARNING)
        if identity:
            others = {roles[a.type].label for a in annotations if a.id != annotation.id
                      and roles.get(a.type) is not None and roles[a.type].kind == ENTITY
                      and a.type != annotation.type and _identity(a, roles[a.type]) == identity}
            if others:
                issue(f"the identifier “{identity}” is also used by entities of another "
                      f"type ({', '.join(sorted(others))}): identity conflict")
    if role.kind in (PROPERTY, RELATION):
        what = "owner" if role.kind == PROPERTY else "subject"
        if not identity:
            issue(f"choose the {what} entity")
        else:
            entity = entity_by_identity(identity, entity_list)
            if entity is None:
                issue(f"no entity has the identifier “{identity}” ({what})")
            elif not _allowed(entity, role.allowed):
                issue(f"“{role.label}” accepts only {_types_text(role.allowed, roles)} as "
                      f"{what}; “{entity.label}” is {entity.type_label}")
    if role.kind == PROPERTY:
        value = value_of(annotation, role, source)
        if not value:
            issue("no value entered", WARNING)
        elif (why := datatype_problem(role.datatype, value)) is not None:
            issue(f"value: {why}")
        if role.max_per_owner is not None and identity:
            same = [a for a in annotations if a.type == annotation.type
                    and _identity(a, role) == identity]
            if len(same) > role.max_per_owner:
                issue(f"“{identity}” has {len(same)} values of “{role.label}” (at most "
                      f"{role.max_per_owner})")
    if role.pointer:
        targets = _pointer_ids(annotation, role.pointer)
        if role.kind == RELATION and not targets:
            issue("choose the object entity")
        if role.max_objects is not None and len(targets) > role.max_objects:
            issue(f"“{role.label}” accepts at most {role.max_objects} object(s)")
        for aid in targets:
            target = by_id.get(aid)
            if target is None:
                issue(f"the object #{aid} does not exist (it was deleted?)")
                continue
            entity = entity_of(target, entity_list)
            if entity is None:
                issue(f"the object “{_text_of(target, source)}” is not an entity mention")
            elif not _allowed(entity, role.objects):
                issue(f"“{role.label}” accepts only {_types_text(role.objects, roles)} as "
                      f"object; “{entity.label}” is {entity.type_label}")
            elif (role.kind == RELATION and not role.reflexive and identity
                  and entity.identity == identity):
                issue(f"“{role.label}” cannot link an entity to itself")
    return out


def _text_of(item, source) -> str:
    return item.label if isinstance(item, EntityRecord) else item.annotated_text(source)


def record_problems(record: EntityRecord, annotations, roles: dict[str, TypeRole],
                    entity_list: list[Entity], records=()) -> list[ModelIssue]:
    """Model problems of an entity register entry."""
    role = roles.get(record.type)
    out: list[ModelIssue] = []
    if role is None or role.kind != ENTITY:
        return [ModelIssue(record.id, ERROR, f"“{record.label}”: {record.type!r} is not an "
                           "entity type of the profile")]
    entity = entity_of(record, entity_list)
    if entity is not None and not entity.has_mention and not role.without_mention:
        hint = (" It is probably a visible name that an earlier version of SemQuill saved "
                "as a separate entry: use Annotate → Repair visible names…, or delete it."
                if not role.identity else " Add a mention, or delete it.")
        out.append(ModelIssue(record.id, ERROR, f"“{record.label}”: the profile does not allow "
                              f"a {role.label} without a mention in the text.{hint}"))
    identity = _identity(record, role)
    if role.identity and not identity:
        out.append(ModelIssue(record.id, WARNING, f"“{record.label}” has no identifier: it "
                              "cannot be an owner or a subject"))
    if identity:
        others = {roles[x.type].label for x in tuple(annotations) + tuple(records)
                  if x.id != record.id and roles.get(x.type) is not None
                  and roles[x.type].kind == ENTITY and x.type != record.type
                  and _identity(x, roles[x.type]) == identity}
        if others:
            out.append(ModelIssue(record.id, ERROR, f"the identifier “{identity}” is also used "
                                  f"by entities of another type ({', '.join(sorted(others))}): "
                                  "identity conflict"))
        twins = [x for x in records if x.id != record.id and x.type == record.type
                 and _identity(x, role) == identity]
        if twins:
            out.append(ModelIssue(record.id, ERROR, f"“{identity}” has more than one register "
                                  "entry"))
    return out


def check_integrity(annotations, source, roles: dict[str, TypeRole],
                    records=()) -> list[ModelIssue]:
    """Every model problem of the project's annotations and register, in document order."""
    annotations, records = tuple(annotations), tuple(records)
    entity_list = entities(annotations, source, roles, records)
    return ([i for a in ordered(annotations, source)
             for i in problems_of(a, annotations, source, roles, entity_list, records)]
            + [i for r in records
               for i in record_problems(r, annotations, roles, entity_list, records)])


def check_new(annotation_type: str, properties: dict, target: Target, annotations, source,
              roles: dict[str, TypeRole], records=()) -> list[ModelIssue]:
    """Problems a new annotation would have (errors block its creation)."""
    new = Annotation("new-annotation", target, annotation_type, properties)
    everything = tuple(annotations) + (new,)
    entity_list = entities(everything, source, roles, records)
    return problems_of(new, everything, source, roles, entity_list, records)


# --- associations (for checking that TEI conserves them) -------------------------------
@dataclass(frozen=True)
class Record:
    """An annotation as read from the project or recovered from TEI."""

    id: str
    type: str
    properties: dict
    text: str
    place: str = "text"  # "text" (annotation on a passage) | "register" (no passage)
    regularised: str | None = None  # regularised form entered by the researcher


@dataclass(frozen=True)
class Associations:
    entities: frozenset  # (entity key, type, frozenset of mention ids)
    properties: frozenset  # (annotation id, type, owner identifier, value)
    relations: frozenset  # (annotation id, type, subject identifier, object ids)
    links: frozenset  # (annotation id, type, object ids) — entity links
    markup: frozenset  # (annotation id, type)
    attributes: frozenset  # (annotation id, attribute, value) — every stored value
    register: frozenset = frozenset()  # (entry id, type, visible name) — entity register
    regularised: frozenset = frozenset()  # (annotation id, regularised form)


def records_of(annotations, source, entries=()) -> list[Record]:
    return ([Record(a.id, a.type, dict(a.properties), a.annotated_text(source),
                    regularised=a.regularised)
             for a in annotations]
            + [Record(r.id, r.type, dict(r.properties), r.label, "register") for r in entries])


def associations(records, roles: dict[str, TypeRole]) -> Associations:
    """The semantic structure stated by a set of annotation records."""
    ents: dict[str, tuple[str, set]] = {}
    props, rels, links, markup, attrs, register = set(), set(), set(), set(), set(), set()
    regularised = set()
    for r in records:
        for name, value in r.properties.items():
            attrs.add((r.id, name, value))
        if r.regularised is not None:
            regularised.add((r.id, r.regularised))
        if r.place == "register":
            register.add((r.id, r.type, r.text))
        role = roles.get(r.type)
        if role is None:
            markup.add((r.id, r.type))
            continue
        identity = (r.properties.get(role.identity) or None) if role.identity else None
        pointers = tuple(sorted(t.lstrip("#") for t in
                                r.properties.get(role.pointer or "", "").split()))
        if role.kind == ENTITY:
            ents.setdefault(identity or r.id, (r.type, set()))[1].add(r.id)
            if role.pointer:
                links.add((r.id, r.type, pointers))
        elif role.kind == PROPERTY:
            value = (r.properties.get(role.value_attribute or "", "")
                     if role.value_source == "attribute" else r.text)
            props.add((r.id, r.type, identity, value))
        elif role.kind == RELATION:
            rels.add((r.id, r.type, identity, pointers))
        else:
            markup.add((r.id, r.type))
    return Associations(frozenset((k, t, frozenset(m)) for k, (t, m) in ents.items()),
                        frozenset(props), frozenset(rels), frozenset(links),
                        frozenset(markup), frozenset(attrs), frozenset(register),
                        frozenset(regularised))


@dataclass(frozen=True)
class Conservation:
    """Whether a serialisation keeps every association of the project."""

    missing: tuple[str, ...]  # stated by the project, absent from the serialisation
    unexpected: tuple[str, ...]  # present in the serialisation only
    counts: dict  # what was compared

    @property
    def conserved(self) -> bool:
        return not self.missing and not self.unexpected


def tei_conservation(project, document) -> Conservation:
    """Compare the project's associations with those recovered from its TEI.

    Reads ``document`` back with the profile only (``tei.reader``); the
    project's annotations are the expected side. A categorised profile is
    needed to know what is an entity, a property or a relation; with a legacy
    profile only the stored attribute values and the types are compared."""
    from semquill.tei.reader import read_records

    roles = classify(project.profile)
    expected = associations(records_of(project.annotations, project.source,
                                       getattr(project, "records", ())), roles)
    recovered = [Record(r.id, r.type, r.properties, r.text, r.place, r.regularised)
                 for r in read_records(document, project.profile)]
    return compare(expected, associations(recovered, roles))


def compare(expected: Associations, actual: Associations) -> Conservation:
    missing, unexpected = [], []
    names = ("entities", "properties", "relations", "links", "markup", "attributes",
             "register", "regularised")
    for name in names:
        a, b = getattr(expected, name), getattr(actual, name)
        missing += [f"{name}: {item}" for item in sorted(a - b, key=repr)]
        unexpected += [f"{name}: {item}" for item in sorted(b - a, key=repr)]
    return Conservation(tuple(missing), tuple(unexpected),
                        {n: len(getattr(expected, n)) for n in names})


# --- RDF preview (the only part that reads the mapping) --------------------------------
@dataclass(frozen=True)
class Preview:
    """RDF the mapping would generate for one annotation, from the real configuration."""

    statement: str  # “subject → relation → object”, in plain words
    triples: tuple[str, ...] = ()  # lines with CURIEs
    messages: tuple[str, ...] = ()


def applicable_rules(rule: ProfileRule, mapping: SemanticMapping | None
                     ) -> tuple[MappingRule, ...]:
    """Mapping rules that may select annotations of this type.

    A rule selects the type's TEI element; its condition, if any, either tests
    an attribute the profile fixes for the type to that value (it applies to
    every annotation of the type) or an attribute entered per annotation (it
    may apply, e.g. a vocabulary rule ``@ref = "#Sale"``)."""
    if mapping is None:
        return ()
    fixed = rule.fixed_attributes
    return tuple(r for r in mapping.rules if r.element == rule.element and (
        r.match is None or (fixed.get(r.match.attribute) == r.match.equals
                            if r.match.attribute in fixed else True)))


def relation_predicates(rule: ProfileRule, pointer: str | None,
                        mapping: SemanticMapping | None) -> list[tuple[str, bool]]:
    """(predicate, inverse) of the mapping properties that read ``pointer`` for the type."""
    if not pointer:
        return []
    return [(p.predicate, p.inverse) for r in applicable_rules(rule, mapping)
            if r.match is None or r.match.attribute in rule.fixed_attributes
            for p in r.properties if p.source == "reference" and p.attribute == pointer]


def describe_relation(role: TypeRole, subject: str, objects: list[str],
                      predicates: list[tuple[str, bool]] = ()) -> str:
    """Human statement of a relation; with mapping predicates, in RDF direction."""
    obj = ", ".join(objects) if objects else "(no object chosen)"
    if not predicates:
        return f"{subject} → {role.label} → {obj}"
    parts = []
    for predicate, inverse in predicates:
        if inverse:
            parts.append(f"{obj} → {predicate} → {subject} (the mapping writes the "
                         "relation from the object to the subject)")
        else:
            parts.append(f"{subject} → {predicate} → {obj}")
    return "; ".join(parts)


def preview(project, annotation_type: str, properties: dict, target: Target | None) -> Preview:
    """Dry run: the triples the loaded mapping would derive from a new annotation.

    Builds a copy of the project with the annotation added, generates TEI and
    RDF with the real generator and mapping, and keeps the triples whose
    provenance is that annotation. Nothing in ``project`` changes."""
    from semquill.project.project import Project  # local: avoid an import cycle
    from semquill.rdf.executor import MappingExecutionError
    from semquill.tei.generator import TEIGenerationError

    roles = classify(project.profile)
    role = roles.get(annotation_type)
    if role is None:
        return Preview("", messages=(f"type {annotation_type!r} is not in the profile",))
    rule = project.profile.rule_for_type(annotation_type)
    records = getattr(project, "records", ())
    entity_list = entities(project.annotations, project.source, roles, records)
    predicates = relation_predicates(rule, role.pointer, project.mapping)
    statement = statement_of(role, properties, project, entity_list, predicates)
    if project.mapping is None:
        return Preview(statement, messages=(NO_MAPPING_MESSAGE,))
    if not applicable_rules(rule, project.mapping):
        return Preview(statement, messages=(
            f"The loaded mapping has no rule for “{role.label}”. The annotation is kept in "
            "the project and in the TEI; it produces no RDF.",))
    if target is None:
        return Preview(statement, messages=("Select the passage (or the subject and object) "
                                            "to preview the RDF.",))
    try:
        copy = Project(project.source, project.profile, project.annotations, project.mapping,
                       records=records)
        new = copy.annotate(target, annotation_type, properties)
        copy.generate_tei()
        result = copy.generate_rdf()
    except (AnnotationError, TEIGenerationError, MappingExecutionError, ValueError) as exc:
        return Preview(statement, messages=(f"The RDF cannot be generated yet: {exc}",))
    graph = result.graph
    lines = [" ".join(_short(t, graph) for t in record.triple) + " ."
             for record in result.provenance.triple_records() if record.annotation_id == new.id]
    if not lines:
        return Preview(statement, messages=("The mapping generates no triple for this "
                                            "annotation as it stands.",))
    return Preview(statement, tuple(dict.fromkeys(lines)))


def _short(term, graph) -> str:
    if term == RDF.type:
        return "a"
    if isinstance(term, URIRef):
        try:
            return graph.namespace_manager.normalizeUri(term)
        except Exception:  # noqa: BLE001 - fall back to the full IRI
            return f"<{term}>"
    return term.n3()


def _object_names(annotation_props: dict, role: TypeRole, annotations, source,
                  entity_list) -> list[str]:
    by_id = {a.id: a for a in annotations}
    names = []
    for token in annotation_props.get(role.pointer or "", "").split():
        anchor = token.lstrip("#")
        entity = entity_at(anchor, entity_list)
        if entity is not None:
            names.append(entity.label)
        elif anchor in by_id:
            names.append(by_id[anchor].annotated_text(source))
        else:
            names.append(f"⚠ {token} (missing)")
    return names


def statement_of(role: TypeRole, properties: dict, project, entity_list,
                 predicates: list[tuple[str, bool]] = ()) -> str:
    """What an annotation being edited states, in plain words."""
    def name(identity: str | None) -> str:
        entity = entity_by_identity(identity, entity_list) if identity else None
        return f"{entity.label} ({identity})" if entity else (identity or "(not chosen)")

    identity = properties.get(role.identity) if role.identity else None
    if role.kind == RELATION:
        objects = _object_names(properties, role, project.annotations, project.source,
                                entity_list)
        return describe_relation(role, name(identity), objects, predicates)
    if role.kind == PROPERTY:
        return f"{role.label} of {name(identity)}"
    if role.kind == ENTITY and role.identity:
        return f"{role.label}: {identity or 'new identifier (generated)'}"
    return ""  # text markup and unclassified types state nothing about entities


# --- reading aids for lists and the entity view ---------------------------------------
def reads_as(annotation: Annotation, annotations, source, roles: dict[str, TypeRole],
             entity_list: list[Entity]) -> str:
    """One line saying what an annotation states, in the researcher's terms."""
    role = roles.get(annotation.type)
    text = annotation.annotated_text(source)
    if role is None or role.kind in (MARKUP, UNCLASSIFIED):
        return f"{text} · {role.label if role else annotation.type}"
    identity = _identity(annotation, role)
    owner = entity_by_identity(identity, entity_list) if identity else None
    who = owner.label if owner else (identity or "⚠ no entity chosen")
    if role.kind == ENTITY:
        line = f"{text} · {role.label}" + (f" · {identity}" if identity else
                                            (" · ⚠ no identifier" if role.identity else ""))
        if annotation.regularised is not None:
            line += f" · regularised: {annotation.regularised}"
        if role.pointer:
            objects = _object_names(annotation.properties, role, annotations, source,
                                    entity_list)
            if objects:
                line += f" → {role.link_label}: {', '.join(objects)}"
        return line
    if role.kind == PROPERTY:
        value = value_of(annotation, role, source)
        shown = value if role.value_source == "text" else f"{value or '⚠ no value'} (“{text}”)"
        if annotation.regularised is not None:
            shown += f" (regularised: {annotation.regularised})"
        return f"{role.label}: {shown} → {who}"
    objects = _object_names(annotation.properties, role, annotations, source, entity_list)
    return f"{who} → {role.label} → {', '.join(objects) or '⚠ no object chosen'}"


@dataclass(frozen=True)
class OverviewItem:
    annotation_id: str  # navigation target
    text: str  # what it states
    passage: str  # its evidence


@dataclass(frozen=True)
class EntityOverview:
    entity: Entity
    mentions: tuple[OverviewItem, ...]
    properties: tuple[OverviewItem, ...]
    outgoing: tuple[OverviewItem, ...]
    incoming: tuple[OverviewItem, ...]


def overview(entity: Entity, annotations, source, roles: dict[str, TypeRole],
             entity_list: list[Entity]) -> EntityOverview:
    """Mentions, properties and relations of one entity, each with its evidence."""
    mentions, properties, outgoing, incoming = [], [], [], []
    mention_ids = set(entity.mentions) | ({entity.record} if entity.record else set())
    for a in ordered(annotations, source):
        role = roles.get(a.type)
        if role is None:
            continue
        passage = a.annotated_text(source)
        item = OverviewItem(a.id, reads_as(a, annotations, source, roles, entity_list),
                            passage)
        identity = _identity(a, role)
        if a.id in entity.mentions:
            mentions.append(OverviewItem(a.id, f"“{passage}”", passage))
            if role.pointer and _pointer_ids(a, role.pointer):
                outgoing.append(item)
            continue
        if role.kind == PROPERTY and entity.identity and identity == entity.identity:
            properties.append(item)
        elif role.kind == RELATION and entity.identity and identity == entity.identity:
            outgoing.append(item)
        if role.pointer and mention_ids & set(_pointer_ids(a, role.pointer)):
            incoming.append(item)
    return EntityOverview(entity, tuple(mentions), tuple(properties), tuple(outgoing),
                          tuple(incoming))
