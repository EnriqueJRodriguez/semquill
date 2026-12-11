"""Semantic annotation operations, in the researcher's terms.

The GUI workspace calls these functions; they contain no Qt and no TEI or RDF
logic. They translate *entity / property / relation / evidence* operations into
the persisted representation read by :mod:`project.workflow` (annotations of
the profile's types, plus the entity register for entities without mention):

* nothing here depends on a mapping;
* identifiers are generated from the profile's template and never asked for;
* restrictions (allowed owners, subjects, objects, cardinalities, datatypes) are
  the profile's, checked before anything is created; refusals change nothing;
* evidence is always a passage of the source, never invented. An entity without
  mention has no evidence of its own (only for types the profile allows).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from semquill.domain.annotation import Annotation, AnnotationError, Target
from semquill.domain.profile import datatype_problem
from semquill.project import workflow as wf
from semquill.project.workflow import ENTITY, ERROR, PROPERTY, RELATION, WorkflowError


# --- a snapshot of the project's semantic model ------------------------------------
@dataclass(frozen=True)
class Model:
    roles: dict
    entities: tuple[wf.Entity, ...]

    def entity(self, key: str) -> wf.Entity:
        found = next((e for e in self.entities if e.key == key), None)
        if found is None:
            raise WorkflowError(f"no entity {key!r} in the project")
        return found

    def entity_with_identity(self, identity: str | None) -> wf.Entity | None:
        return wf.entity_by_identity(identity, list(self.entities)) if identity else None


def model(project) -> Model:
    roles = wf.classify(project.profile)
    return Model(roles, tuple(wf.entities(project.annotations, project.source, roles,
                                          project.records, project.labels)))


def _role(m: Model, annotation_type: str, kind: str) -> wf.TypeRole:
    role = m.roles.get(annotation_type)
    if role is None or role.kind != kind:
        names = {ENTITY: "an entity", PROPERTY: "a property", RELATION: "a relation"}
        raise WorkflowError(f"“{annotation_type}” is not {names[kind]} type of the profile")
    return role


def _refuse(what: str, issues) -> None:
    errors = [i.message for i in issues if i.severity == ERROR]
    if errors:
        raise WorkflowError(f"the {what} was not created: " + "; ".join(errors) + ".")


# --- entities -------------------------------------------------------------------------
def new_identity(project, annotation_type: str) -> str | None:
    """The identifier a new entity of this type would receive (profile template)."""
    m = model(project)
    role = _role(m, annotation_type, ENTITY)
    if not role.identity:
        return None
    return wf.policy_for(project.profile).new(
        annotation_type, wf.used_identities(project.annotations, m.roles, project.records))


def create_entity(project, target: Target, annotation_type: str,
                  name: str | None = None) -> wf.Entity:
    """A new entity whose first mention is the selected passage.

    Its identifier is generated. ``name`` is a visible name different from the
    passage: a label of the entity (project data, never exported), not a second
    entity. The mention keeps its passage."""
    m = model(project)
    role = _role(m, annotation_type, ENTITY)
    props = {}
    if role.identity:
        props[role.identity] = new_identity(project, annotation_type)
    _refuse("entity", wf.check_new(annotation_type, props, target, project.annotations,
                                   project.source, m.roles, project.records))
    mention = project.annotate(target, annotation_type, props)
    name = (name or "").strip()
    if name and name != mention.annotated_text(project.source):
        project.set_label(props.get(role.identity) or mention.id, name)
    return _entity_holding(project, mention.id)


def create_entity_without_mention(project, annotation_type: str, name: str) -> wf.Entity:
    """A new entity that the text does not mention directly (register entry only).

    Allowed only for types the profile declares ``without_mention``; no passage is
    fabricated. Its identifier is generated."""
    m = model(project)
    role = _role(m, annotation_type, ENTITY)
    if not role.without_mention:
        raise WorkflowError(f"the profile does not allow a {role.label} without a mention in "
                            "the text: select the passage that mentions it")
    name = (name or "").strip()
    if not name:
        raise WorkflowError("give the entity a visible name")
    props = {role.identity: new_identity(project, annotation_type)} if role.identity else {}
    try:
        record = project.add_record(annotation_type, name, props)
    except AnnotationError as exc:
        raise WorkflowError(f"the entity was not created: {exc}") from exc
    return _entity_holding(project, record.id)


def add_mention(project, entity_key: str, target: Target) -> Annotation:
    """Link a passage to an existing entity (a new mention, same identifier)."""
    m = model(project)
    entity = m.entity(entity_key)
    role = m.roles[entity.annotation_type]
    if not role.identity or not entity.identity:
        raise WorkflowError(f"a {role.label} has no shared identifier in this profile: each "
                            "passage is an entity of its own")
    for mention_id in entity.mentions:
        if project.annotation(mention_id).target == target:
            raise WorkflowError("this passage is already a mention of the entity")
    props = {role.identity: entity.identity}
    _refuse("mention", wf.check_new(entity.annotation_type, props, target, project.annotations,
                                    project.source, m.roles, project.records))
    return project.annotate(target, entity.annotation_type, props)


def set_visible_name(project, entity_key: str, name: str) -> wf.Entity:
    """Change the name shown for an entity. It never creates or removes an entity and
    never changes TEI or RDF of an entity with mentions (the name is a label of the
    project). Clearing it returns to the first mention's text. The name of an entity
    without mention is its register entry's text, so a mapping that reads that text
    (declared by the mapping author) sees the new name."""
    m = model(project)
    entity = m.entity(entity_key)
    name = (name or "").strip()
    if not entity.has_mention:
        if not name:
            raise WorkflowError("an entity without mention needs a visible name")
        project.set_label(entity.key, None)
        project.modify_record(entity.record, label=name)
        return _entity_holding(project, entity.anchor)
    first = project.annotation(entity.mentions[0]).annotated_text(project.source)
    project.set_label(entity.key, None if name in ("", first) else name)
    return _entity_holding(project, entity.anchor)


def _entity_holding(project, anchor_id: str) -> wf.Entity:
    found = wf.entity_at(anchor_id, list(model(project).entities))
    assert found is not None
    return found


def search(entities, text: str = "", annotation_type: str | None = None) -> list[wf.Entity]:
    """Entities whose visible name or identifier contains ``text`` (case-insensitive)."""
    needle = text.strip().casefold()
    return [e for e in entities
            if (annotation_type is None or e.annotation_type == annotation_type)
            and (not needle or needle in e.label.casefold()
                 or needle in (e.identity or "").casefold())]


def disambiguated(entities) -> dict[str, str]:
    """entity key -> label for choosers; identifiers are shown only when names repeat."""
    names: dict[str, int] = {}
    for e in entities:
        names[(e.label, e.type_label)] = names.get((e.label, e.type_label), 0) + 1
    return {e.key: f"{e.label} · {e.type_label}"
            + (f" ({e.identity or e.key})" if names[(e.label, e.type_label)] > 1 else "")
            for e in entities}


# --- deleting an entity ---------------------------------------------------------------
@dataclass(frozen=True)
class DeletePlan:
    entity: wf.Entity
    mentions: tuple[str, ...]
    register: tuple[str, ...]
    dependents: tuple[str, ...]  # properties, relations about it or pointing to it
    descriptions: tuple[str, ...] = field(default=())

    def summary(self) -> str:
        text = (f"“{self.entity.label}”: {len(self.mentions)} mention(s)"
                + (" and its register entry" if self.register else "") + " will be deleted.")
        if self.dependents:
            text += (f" {len(self.dependents)} property(ies)/relation(s) depend on it: "
                     + "; ".join(self.descriptions) + ".")
        return text


def plan_delete(project, entity_key: str) -> DeletePlan:
    m = model(project)
    entity = m.entity(entity_key)
    anchors = set(entity.mentions) | ({entity.record} if entity.record else set())
    dependents, lines = [], []
    entity_list = list(m.entities)
    for a in project.annotations:
        if a.id in anchors:
            continue
        role = m.roles.get(a.type)
        if role is None or role.kind not in (ENTITY, PROPERTY, RELATION):
            continue
        about = (role.kind in (PROPERTY, RELATION) and entity.identity
                 and a.properties.get(role.identity or "") == entity.identity)
        points = role.pointer and anchors & {t.lstrip("#") for t in
                                             a.properties.get(role.pointer, "").split()}
        if about or points:
            dependents.append(a.id)
            lines.append(wf.reads_as(a, project.annotations, project.source, m.roles,
                                     entity_list))
    return DeletePlan(entity, entity.mentions, (entity.record,) if entity.record else (),
                      tuple(dependents), tuple(lines))


def delete_entity(project, entity_key: str, with_dependents: bool = False) -> DeletePlan:
    """Delete an entity; refused (nothing changes) if others depend on it, unless
    ``with_dependents``: then its properties and relations are deleted too."""
    plan = plan_delete(project, entity_key)
    if plan.dependents and not with_dependents:
        raise WorkflowError(plan.summary() + " Delete them first, or delete them together.")
    for annotation_id in plan.dependents + plan.mentions:
        project.delete_annotation(annotation_id)
    for record_id in plan.register:
        project.delete_record(record_id)
    project.set_label(plan.entity.key, None)
    return plan


# --- values held by the entity itself (contract 3) -----------------------------------
@dataclass(frozen=True)
class EntityValue:
    """A value the profile lets the researcher state on the entity's own element
    (e.g. a date's normalised value, TEI ``date/@when``). Entered by hand, never
    inferred; its evidence is the mention that carries it."""

    attribute: str
    label: str
    datatype: str
    value: str | None  # None: not defined
    holder: str  # the mention (or register entry) that carries it
    evidence: str | None  # that mention's passage; None for an entity without mention


# The regularised form of an entity (contract 4) is offered among its values under this
# key, which can never be a TEI attribute name. It is held by one mention, like a value.
REGULARISED = "(regularised)"
REGULARISED_LABEL = "Regularised form"


def entity_values(project, entity_key: str) -> list[EntityValue]:
    m = model(project)
    entity = m.entity(entity_key)
    role = m.roles[entity.annotation_type]
    rule = project.profile.rule_for_type(entity.annotation_type)
    items = [project.annotation(i) for i in entity.mentions]
    if entity.record:
        items.append(project.record(entity.record))
    out = []
    mentions = [project.annotation(i) for i in entity.mentions]
    if role.regularised and mentions:
        holder = next((a for a in mentions if a.regularised is not None), None)
        anchor = holder or mentions[0]
        out.append(EntityValue(REGULARISED, REGULARISED_LABEL, "string",
                               holder.regularised if holder else None, anchor.id,
                               anchor.annotated_text(project.source)))
    for name in role.values:
        spec = rule.attribute(name)
        holder = next((x for x in items if x.properties.get(name)), None)
        anchor = holder or (items[0] if items else None)
        evidence = (anchor.annotated_text(project.source)
                    if anchor is not None and hasattr(anchor, "target") else None)
        out.append(EntityValue(name, spec.label or name, spec.datatype or "string",
                               holder.properties[name] if holder else None,
                               anchor.id if anchor else "", evidence))
    return out


def set_entity_value(project, entity_key: str, attribute: str, value: str | None):
    """Enter, change or (with None/empty) clear a value of the entity. The value is
    stored on the mention that already carries it, else on the first mention (or the
    register entry). Refused, changing nothing, if invalid for its datatype."""
    m = model(project)
    entity = m.entity(entity_key)
    role = m.roles[entity.annotation_type]
    if attribute == REGULARISED:
        current = next((v for v in entity_values(project, entity_key)
                        if v.attribute == REGULARISED), None)
        if current is None:
            raise WorkflowError(f"a {role.label} without mention, or of a type the profile "
                                "gives no regularised form, cannot have one")
        return set_regularised_form(project, current.holder, value)
    if attribute not in role.values:
        raise WorkflowError(f"the profile declares no value @{attribute} for a {role.label}")
    rule = project.profile.rule_for_type(entity.annotation_type)
    spec = rule.attribute(attribute)
    value = (value or "").strip()
    if value and (why := datatype_problem(spec.datatype, value)) is not None:
        raise WorkflowError(f"{spec.label or attribute}: {why}")
    current = next((v for v in entity_values(project, entity_key) if v.attribute == attribute))
    holder = current.holder
    if holder in {a.id for a in project.annotations}:
        props = dict(project.annotation(holder).properties)
        props.pop(attribute, None)
        if value:
            props[attribute] = value
        return project.modify_annotation(holder, properties=props)
    props = dict(project.record(holder).properties)
    props.pop(attribute, None)
    if value:
        props[attribute] = value
    return project.modify_record(holder, properties=props)


# --- repairing visible names saved by an earlier version as register entries ----------
@dataclass(frozen=True)
class LabelRepair:
    record_id: str
    name: str
    kind: str  # "label" (attached by identifier) | "orphan" (type without identifier)
    entity_key: str | None  # the entity the name will be given to; None: decide by hand
    description: str


def plan_label_repair(project) -> list[LabelRepair]:
    """Register entries that an earlier version created as visible names (a defect
    since corrected). Read-only. Entries of entities that really have no mention are not
    touched.

    * ``label``: an entry attached by its identifier to an entity with mentions: it
      becomes that entity's label (it no longer appears in TEI/RDF).
    * ``orphan``: an entry of a type without identifier (e.g. a Date) and without
      mention, which the profile does not allow: it is given, as label, to the only
      mention of that type that has no label of its own; if there is no such single
      mention, the case is listed for the researcher to decide (nothing is guessed)."""
    m = model(project)
    labels = project.labels
    out = []
    for record in project.records:
        role = m.roles.get(record.type)
        entity = wf.entity_of(record, list(m.entities))
        if role is None or entity is None:
            continue
        if entity.has_mention:
            out.append(LabelRepair(record.id, record.label, "label", entity.key,
                                   f"“{record.label}” becomes the visible name of the "
                                   f"{role.label} {entity.key}"))
        elif not role.without_mention and not role.identity:
            candidates = [e for e in m.entities if e.annotation_type == record.type
                          and e.has_mention and e.key not in labels]
            key = candidates[0].key if len(candidates) == 1 else None
            out.append(LabelRepair(
                record.id, record.label, "orphan", key,
                f"“{record.label}” becomes the visible name of the {role.label} mentioned as "
                f"“{candidates[0].label}”" if key else
                f"“{record.label}”: {len(candidates)} {role.label} mentions without a name — "
                "decide by hand (delete the entry, or rename the right mention)"))
    return out


def apply_label_repair(project, plan: list[LabelRepair]) -> int:
    """Apply the decided items of a plan (those with an entity). Returns how many."""
    done = 0
    for item in plan:
        if item.entity_key is None:
            continue
        project.set_label(item.entity_key, item.name)
        project.delete_record(item.record_id)
        done += 1
    return done


# --- properties -----------------------------------------------------------------------


def property_types(m: Model, owner: wf.Entity | None) -> list[wf.TypeRole]:
    """Property types the profile allows for this owner (all, without an owner)."""
    return [r for r in wf.types_of_kind(m.roles, PROPERTY)
            if owner is None or not r.allowed or owner.annotation_type in r.allowed]


def owner_candidates(project, target: Target | None, annotation_type: str | None = None
                     ) -> list[wf.Entity]:
    """Entities with a mention containing the passage (innermost first) that may own
    a property of ``annotation_type``."""
    if target is None:
        return []
    m = model(project)
    allowed = m.roles[annotation_type].allowed if annotation_type in m.roles else ()
    return wf.owner_candidates(target, project.annotations, m.roles, list(m.entities), allowed)


def add_property(project, owner_key: str, annotation_type: str, target: Target,
                 normalised: str | None = None, regularised: str | None = None) -> Annotation:
    """A property of ``owner`` whose evidence (and textual value) is ``target``.

    ``normalised`` is the separate normalised value, for types whose value is kept in
    an attribute (e.g. a date's ISO value); refused for types that cannot keep it.
    ``regularised`` is a regularised form of the passage, for types that allow it."""
    m = model(project)
    role = _role(m, annotation_type, PROPERTY)
    owner = m.entity(owner_key)
    if not owner.identity:
        raise WorkflowError(f"“{owner.label}” has no identifier, so it cannot own properties")
    props = {role.identity: owner.identity}
    if normalised not in (None, ""):
        if role.value_source != "attribute":
            raise WorkflowError(f"“{role.label}” keeps no normalised value: its value is the "
                                "selected passage")
        if (why := datatype_problem(role.datatype, normalised)) is not None:
            raise WorkflowError(f"the property was not created: value: {why}.")
        props[role.value_attribute] = normalised
    regularised = (regularised or "").strip() or None
    if regularised is not None and not role.regularised:
        raise WorkflowError(f"“{role.label}” keeps no regularised form")
    _refuse("property", wf.check_new(annotation_type, props, target, project.annotations,
                                     project.source, m.roles, project.records))
    return project.annotate(target, annotation_type, props, regularised=regularised)


def set_regularised_form(project, annotation_id: str, value: str | None) -> Annotation:
    """Enter, change or (with None/empty) remove the regularised form of a mention or a
    property. The passage as written is never changed; nothing is derived from it."""
    m = model(project)
    a = project.annotation(annotation_id)
    role = m.roles.get(a.type)
    if role is None or not role.regularised:
        raise WorkflowError(f"“{role.label if role else a.type}” keeps no regularised form")
    return project.modify_annotation(annotation_id, regularised=(value or "").strip() or None)


def set_normalised_value(project, annotation_id: str, value: str) -> Annotation:
    """Change (or clear) the normalised value of a property."""
    m = model(project)
    a = project.annotation(annotation_id)
    role = _role(m, a.type, PROPERTY)
    if role.value_source != "attribute":
        raise WorkflowError(f"“{role.label}” keeps no normalised value")
    props = dict(a.properties)
    if value:
        if (why := datatype_problem(role.datatype, value)) is not None:
            raise WorkflowError(f"value: {why}")
        props[role.value_attribute] = value
    else:
        props.pop(role.value_attribute, None)
    return project.modify_annotation(annotation_id, properties=props)


# --- relations ------------------------------------------------------------------------
def relation_types(m: Model, subject: wf.Entity | None,
                   obj: wf.Entity | None = None) -> list[wf.TypeRole]:
    """Relation types the profile allows between ``subject`` and ``obj`` (either may be
    unknown yet)."""
    out = []
    for r in wf.types_of_kind(m.roles, RELATION):
        if subject is not None and r.allowed and subject.annotation_type not in r.allowed:
            continue
        if obj is not None and r.objects and obj.annotation_type not in r.objects:
            continue
        if (subject is not None and obj is not None and subject.key == obj.key
                and not r.reflexive):
            continue
        out.append(r)
    return out


def object_candidates(m: Model, role: wf.TypeRole, subject: wf.Entity | None
                      ) -> list[wf.Entity]:
    return [c.entity for c in wf.object_choices(role, list(m.entities), m.roles,
                                                subject.identity if subject else None)
            if c.allowed]


def relation_evidence(project, subject_key: str, object_key: str) -> Target | None:
    """A passage stating both participants, when they are mentioned in one paragraph."""
    m = model(project)
    subject, obj = m.entity(subject_key), m.entity(object_key)
    if not subject.mentions or not obj.mentions:
        return None
    mentions = [project.annotation(i) for i in subject.mentions]
    best = None
    for object_mention in obj.mentions:
        span = wf.evidence_span(mentions, project.annotation(object_mention),
                                project.annotations)
        if span is not None and (best is None or span.end - span.start < best.end - best.start):
            best = span
    return best


def create_relation(project, subject_key: str, annotation_type: str, object_key: str,
                    target: Target | None = None) -> Annotation:
    """Subject → relation → object, with ``target`` (or a passage covering both
    participants) as evidence."""
    m = model(project)
    role = _role(m, annotation_type, RELATION)
    subject, obj = m.entity(subject_key), m.entity(object_key)
    if not subject.identity:
        raise WorkflowError(f"“{subject.label}” has no identifier, so it cannot be a subject")
    target = target or relation_evidence(project, subject_key, object_key)
    if target is None:
        raise WorkflowError("select in the text the passage that states this relation (its "
                            "evidence)")
    props = {role.identity: subject.identity, role.pointer: f"#{obj.anchor}"}
    _refuse("relation", wf.check_new(annotation_type, props, target, project.annotations,
                                     project.source, m.roles, project.records))
    return project.annotate(target, annotation_type, props)


def change_relation(project, annotation_id: str, subject_key: str | None = None,
                    object_key: str | None = None) -> Annotation:
    """Change the subject and/or object of a relation (its evidence stays)."""
    m = model(project)
    a = project.annotation(annotation_id)
    role = _role(m, a.type, RELATION)
    props = dict(a.properties)
    if subject_key is not None:
        subject = m.entity(subject_key)
        if not subject.identity:
            raise WorkflowError(f"“{subject.label}” has no identifier")
        props[role.identity] = subject.identity
    if object_key is not None:
        props[role.pointer] = f"#{m.entity(object_key).anchor}"
    others = [x for x in project.annotations if x.id != annotation_id]
    _refuse("relation", wf.check_new(a.type, props, a.target, others, project.source, m.roles,
                                     project.records))
    return project.modify_annotation(annotation_id, properties=props)


# --- lists for the Properties and Relations views ---------------------------------------
@dataclass(frozen=True)
class Assertion:
    annotation_id: str
    kind: str
    type_label: str
    text: str  # what it states, in plain words
    passage: str  # its evidence
    subject_key: str | None  # owner (property) / subject (relation)
    problems: tuple[str, ...] = ()


def assertions(project, kind: str) -> list[Assertion]:
    m = model(project)
    entity_list = list(m.entities)
    issues: dict[str, list[str]] = {}
    for i in wf.check_integrity(project.annotations, project.source, m.roles, project.records):
        issues.setdefault(i.annotation_id, []).append(i.message)
    out = []
    for a in wf.ordered(project.annotations, project.source):
        role = m.roles.get(a.type)
        if role is None or role.kind != kind:
            continue
        owner = m.entity_with_identity(a.properties.get(role.identity or ""))
        out.append(Assertion(a.id, kind, role.label,
                             wf.reads_as(a, project.annotations, project.source, m.roles,
                                         entity_list),
                             a.annotated_text(project.source), owner.key if owner else None,
                             tuple(issues.get(a.id, ()))))
    return out


# --- TEI export: what the TEI can represent ------------------------------------------------
@dataclass(frozen=True)
class TEIExportReport:
    """What a TEI export of the project will contain, before generating it."""

    annotations: int
    overlapping: tuple[str, ...]  # annotations written stand-off (their span crosses another)
    register: tuple[str, ...]  # entities without mention / visible names
    standoff_supported: bool  # the profile's schema accepts the stand-off lists

    @property
    def needs_standoff(self) -> bool:
        return bool(self.overlapping or self.register)

    @property
    def representable(self) -> bool:
        """True if valid TEI can represent every annotation of the project."""
        return not self.needs_standoff or self.standoff_supported

    def lines(self) -> list[str]:
        out = [f"{self.annotations} annotation(s) on passages of the text."]
        if self.overlapping:
            out.append(f"{len(self.overlapping)} annotation(s) cross other passages: they are "
                       "written after the text, with anchors marking their passage.")
        if self.register:
            out.append(f"{len(self.register)} entity register entry(ies) (entities without "
                       "mention or visible names): written after the text.")
        if self.needs_standoff and not self.standoff_supported:
            out.append("The schema of the active profile does not accept these lists: the "
                       "TEI keeps them but will not be valid against it. Use a profile with "
                       "the bundled semantic schema (tei_semantic.rng).")
        return out


def tei_export_report(project) -> TEIExportReport:
    from semquill.profiles.capabilities import supports_standoff
    from semquill.tei.generator import split_inline

    overlapping = []
    for block in project.source.blocks:
        _, crossing = split_inline([a for a in project.annotations
                                    if a.target.block_id == block.id])
        overlapping += [a.id for a in crossing]
    return TEIExportReport(len(project.annotations), tuple(overlapping),
                           tuple(r.id for r in project.records),
                           supports_standoff(project.profile.schema_path))


# --- RDF traceability, in the researcher's terms ---------------------------------------------
@dataclass(frozen=True)
class TripleOrigin:
    """One derivation of a triple: the rule, the TEI node and what it was annotated from."""

    mapping_rule_id: str
    tei_node_id: str
    statement: str  # what the annotation (or register entry) states, in plain words
    evidence: str | None  # its passage; None for an entity without mention
    annotation_id: str | None
    target_statement: str | None = None  # for relations: the object's entity
    target_annotation_id: str | None = None


def triple_origins(project, triple) -> list[TripleOrigin]:
    """Every recorded derivation of ``triple`` in the current RDF (several when a
    rule derives it from several nodes, or several rules derive it)."""
    m = model(project)
    entity_list = list(m.entities)
    annotations = {a.id: a for a in project.annotations}
    records = {r.id: r for r in project.records}

    def describe(node_id: str | None) -> tuple[str, str | None]:
        if node_id in annotations:
            a = annotations[node_id]
            return (wf.reads_as(a, project.annotations, project.source, m.roles, entity_list),
                    a.annotated_text(project.source))
        if node_id in records:
            r = records[node_id]
            role = m.roles.get(r.type)
            return (f"{r.label} · {role.label if role else r.type} (entity without mention)",
                    None)
        return (f"TEI node {node_id}" if node_id else "", None)

    out = []
    for record in project.provenance.for_triple(triple):
        statement, evidence = describe(record.tei_node_id)
        target = describe(record.target_tei_node_id)[0] if record.target_tei_node_id else None
        out.append(TripleOrigin(record.mapping_rule_id, record.tei_node_id, statement, evidence,
                                record.annotation_id, target, record.target_annotation_id))
    return out
