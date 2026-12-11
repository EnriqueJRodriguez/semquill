"""Mapping-aware repair guidance for SHACL results (read-only).

A repair candidate is an editable upstream input — an annotation attribute,
i.e. a TEI attribute — that the *active mapping* reads to produce the RDF
property a SHACL result is about. Candidates are derived only from:

* the SHACL result (focus node, predicate path, value, constraint component);
* provenance of the current RDF (which rule and TEI node / annotation
  produced the focus resource, or the reported triple);
* the rules of the active ``SemanticMapping`` (which TEI attribute feeds the
  predicate); and
* the profile (whether that attribute is editable on the annotation).

Algorithm
---------
Missing value (``sh:MinCountConstraintComponent`` with an IRI path P):
for every resource derivation of the focus node, each property of the
deriving mapping rule whose expanded predicate is P and whose value comes
from attribute @a is a candidate *if the annotation has no value for @a*
(an empty attribute yields no triple, which is exactly the missing value).
Such candidates establish the cause: ``RepairGuidance.establishes_cause``.

Reported value (datatype, class, node kind, pattern, other components with
``sh:value``): every triple derivation of (focus, P, value) whose rule maps
P from attribute @a, where the annotation's @a actually yields that value,
is a candidate "supplying the value". The value *or* the mapping (datatype,
term kind) may be at fault, so such candidates never establish a cause.

Anything else yields no candidate and an explanatory note. Nothing is
mutated and no value is ever proposed.
"""

from __future__ import annotations

from dataclasses import dataclass

from rdflib import SH, Graph, Literal, URIRef

from semquill.domain.annotation import Annotation, Target
from semquill.domain.mapping import MappingError, SemanticMapping
from semquill.domain.profile import TEIProfile
from semquill.provenance.store import ProvenanceStore
from semquill.validation.result import Layer, ValidationReport, ValidationResult

MISSING = "missing_value"
SUPPLIES = "supplies_value"


@dataclass(frozen=True, slots=True)
class RepairCandidate:
    kind: str  # MISSING | SUPPLIES
    annotation_id: str
    attribute: str  # TEI attribute == annotation property
    mapping_rule_id: str
    tei_node_id: str
    tei_element: str
    predicate: str  # expanded predicate IRI
    predicate_curie: str  # as written in the mapping
    source_target: Target | None
    current_value: str | None
    reason: str


@dataclass(frozen=True, slots=True)
class RepairGuidance:
    candidates: tuple[RepairCandidate, ...] = ()
    establishes_cause: bool = False  # True only for missing-value candidates
    note: str = ""

    @property
    def unique(self) -> RepairCandidate | None:
        """The candidate to highlight automatically: one, and causally established."""
        if self.establishes_cause and len(self.candidates) == 1:
            return self.candidates[0]
        return None


def repair_guidance(result: ValidationResult, mapping: SemanticMapping | None,
                    provenance: ProvenanceStore, annotations: dict[str, Annotation],
                    profile: TEIProfile) -> RepairGuidance:
    if result.layer is not Layer.SHACL:
        return RepairGuidance(note="Repair guidance is only computed for SHACL results.")
    if mapping is None:
        return RepairGuidance(note="No semantic mapping is active.")
    path = result.result_path
    if not isinstance(path, URIRef) or result.focus_node is None:
        return RepairGuidance(note="The result has no simple property path, so no specific "
                                   "editable field can be identified.")
    resolver = _Resolver(mapping, annotations, profile, path)
    if result.constraint == str(SH.MinCountConstraintComponent):
        return resolver.missing(provenance.for_resource(result.focus_node))
    if result.value is not None:
        return resolver.supplying(provenance.for_triple((result.focus_node, path, result.value)),
                                  result.value)
    return RepairGuidance(note="No specific editable field can be identified for this "
                               "constraint; inspect the shape and the mapping.")


class _Resolver:
    def __init__(self, mapping, annotations, profile, predicate: URIRef) -> None:
        self.mapping, self.annotations, self.profile = mapping, annotations, profile
        self.predicate = predicate

    def _properties(self, rule_id: str):
        """(rule, property) pairs of ``rule_id`` that generate the predicate."""
        try:
            rule = self.mapping.rule(rule_id)
        except MappingError:
            return []
        return [(rule, prop) for prop in rule.properties
                if self.mapping.expand(prop.predicate) == str(self.predicate)]

    def _editable(self, annotation: Annotation, attribute: str) -> bool:
        return self.profile.rule_for_type(annotation.type).attribute(attribute) is not None

    def missing(self, records) -> RepairGuidance:
        p = _curie_or_iri(self.mapping, self.predicate)
        candidates, notes, mapped = [], [], False
        for rec in records:
            for rule, prop in self._properties(rec.mapping_rule_id):
                mapped = True
                if prop.source == "constant":
                    notes.append(f"Rule “{rule.id}” states {prop.predicate} as a constant; the "
                                 "mapping would have to change.")
                    continue
                if prop.source == "regularised":
                    notes.append(f"Rule “{rule.id}” takes {prop.predicate} from the regularised "
                                 f"form of <{rule.element}>; it can be entered on the annotation "
                                 "(Regularised form).")
                    continue
                if prop.contained is not None:
                    notes.append(f"Rule “{rule.id}” reads {prop.predicate} from the "
                                 f"<{prop.contained}> elements inside <{rule.element}>; annotate "
                                 f"that part of the passage (with its value) to supply it.")
                    continue
                if prop.source not in ("attribute", "reference"):
                    notes.append(f"Rule “{rule.id}” takes {prop.predicate} from the element text, "
                                 "which comes from the immutable source.")
                    continue
                annotation = self.annotations.get(rec.annotation_id or "")
                if annotation is None or not self._editable(annotation, prop.attribute):
                    notes.append(f"Rule “{rule.id}” reads @{prop.attribute} of <{rule.element}>, "
                                 "but it is not an editable annotation attribute here; the mapping "
                                 "would have to change.")
                    continue
                current = annotation.properties.get(prop.attribute)
                if current:
                    notes.append(f"@{prop.attribute} of annotation {annotation.id} already has a "
                                 f"value (“{current}”); the cause could not be established.")
                    continue
                candidates.append(RepairCandidate(
                    MISSING, annotation.id, prop.attribute, rule.id, rec.tei_node_id,
                    rule.element, str(self.predicate), prop.predicate, rec.source_target, None,
                    f"The active mapping rule “{rule.id}” reads @{prop.attribute} of "
                    f"<{rule.element}> to generate {prop.predicate}"
                    + (" (a link to another annotation)" if prop.source == "reference" else "")
                    + ". It is currently empty."))
        candidates = _unique(candidates)
        if not mapped:
            notes.append(f"No rule of the active mapping that produced this resource generates "
                         f"{p}; the mapping (or the shapes) would have to change.")
        return RepairGuidance(tuple(candidates), bool(candidates), " ".join(_dedupe(notes)))

    def supplying(self, records, value) -> RepairGuidance:
        candidates, notes = [], []
        for rec in records:
            annotation = self.annotations.get(rec.annotation_id or "")
            for rule, prop in self._properties(rec.mapping_rule_id):
                if prop.source != "attribute":
                    notes.append(f"Rule “{rule.id}” takes {prop.predicate} from the element text "
                                 "(immutable source); consider the mapping instead.")
                    continue
                if annotation is None or not self._editable(annotation, prop.attribute):
                    continue
                current = annotation.properties.get(prop.attribute)
                if current is None or not self._yields(prop, current, value):
                    continue
                candidates.append(RepairCandidate(
                    SUPPLIES, annotation.id, prop.attribute, rule.id, rec.tei_node_id,
                    rule.element, str(self.predicate), prop.predicate, rec.source_target, current,
                    f"@{prop.attribute} of <{rule.element}> supplies the reported value through "
                    f"mapping rule “{rule.id}” ({prop.predicate}). The value, or the mapping's "
                    "datatype/term settings, may need to change."))
        candidates = _unique(candidates)
        if not candidates:
            notes.append("No editable annotation attribute supplying the reported value could "
                         "be identified.")
        return RepairGuidance(tuple(candidates), False, " ".join(_dedupe(notes)))

    def _yields(self, prop, current: str, value) -> bool:
        """Does the attribute value produce exactly the reported RDF term?"""
        if prop.term == "iri":
            try:
                return isinstance(value, URIRef) and self.mapping.resolve_iri(current) == str(value)
            except MappingError:
                return False
        return isinstance(value, Literal) and str(value) == current  # attributes are not normalised


@dataclass(frozen=True, slots=True)
class VerifiedRepair:
    """Evidence that an edit to a repair candidate produced the mapped RDF value
    and that the result it addressed is no longer reported. Not a claim that
    the edit was the only cause of conformance."""

    annotation_id: str
    passage: str
    attribute: str
    value: str
    predicate: str
    predicate_curie: str
    rdf_value: str  # N-Triples form of the generated object
    mapping_rule_id: str
    conforms: bool
    remaining_results: int


def verify_repair(candidate: RepairCandidate, original: ValidationResult, value: str,
                  annotation: Annotation, passage: str, rdf: Graph,
                  provenance: ProvenanceStore, report: ValidationReport) -> VerifiedRepair | None:
    """All conditions must hold, otherwise None:

    1. the candidate established a missing value and still names this annotation;
    2. the annotation's attribute now holds ``value``;
    3. the current RDF contains (focus, predicate, literal) with lexical form
       ``value`` whose triple provenance records this annotation and mapping
       rule (IRI-valued properties are not verified);
    4. the current SHACL report no longer contains a result with the same focus
       node, path, constraint component and source shape as ``original``.
    """
    if candidate.kind != MISSING or annotation.id != candidate.annotation_id:
        return None
    if annotation.properties.get(candidate.attribute) != value or original.focus_node is None:
        return None
    predicate = URIRef(candidate.predicate)
    produced = None
    for obj in rdf.objects(original.focus_node, predicate):
        # Only literal values can be compared with the entered text without
        # re-deriving the mapping; IRI-valued repairs are left unverified.
        if not isinstance(obj, Literal) or str(obj) != value:
            continue
        records = provenance.for_triple((original.focus_node, predicate, obj))
        if any(r.annotation_id == annotation.id and r.mapping_rule_id == candidate.mapping_rule_id
               for r in records):
            produced = obj
            break
    if produced is None:
        return None
    key = _result_key(original)
    if any(_result_key(r) == key for r in report.results):
        return None
    return VerifiedRepair(annotation.id, passage, candidate.attribute, value, candidate.predicate,
                          candidate.predicate_curie, produced.n3(), candidate.mapping_rule_id,
                          report.conforms, len(report.results))


def _result_key(r: ValidationResult):
    return (r.focus_node, r.result_path, r.constraint, r.source_shape)


def _unique(candidates: list[RepairCandidate]) -> list[RepairCandidate]:
    seen, out = set(), []
    for c in candidates:
        if (c.annotation_id, c.attribute) not in seen:
            seen.add((c.annotation_id, c.attribute))
            out.append(c)
    return out


def _dedupe(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def _curie_or_iri(mapping: SemanticMapping, iri: URIRef) -> str:
    for prefix, ns in mapping.namespaces.items():
        if str(iri).startswith(ns) and len(str(iri)) > len(ns):
            return f"{prefix}:{str(iri)[len(ns):]}"
    return f"<{iri}>"
