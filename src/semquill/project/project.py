"""In-memory project: owns inputs, derived artifacts and their states.

This is the application-service entry point the GUI will use; it contains
no transformation logic of its own. Persistence lives in ``persistence.py``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Mapping

from lxml import etree
from rdflib import Graph

from semquill.domain.annotation import (
    Annotation,
    AnnotationError,
    AnnotationSet,
    EntityRecord,
    EntityRegister,
    Target,
    new_record_id,
)
from semquill.domain.artifacts import (
    Artifact,
    ArtifactState,
    ArtifactStates,
    StaleArtifactError,
)
from semquill.domain.mapping import MappingError, SemanticMapping
from semquill.domain.profile import ProfileError, TEIProfile
from semquill.domain.source import SourceDocument
from semquill.provenance.store import ProvenanceStore
from semquill.provenance.trace import trace_report
from semquill.project.origin import DocumentaryOrigin
from semquill.project.repair import (
    RepairCandidate,
    RepairGuidance,
    VerifiedRepair,
    repair_guidance,
    verify_repair,
)
from semquill.rdf.executor import MappingExecutionError, MappingResult, execute_mapping
from semquill.tei.document import TEIDocument
from semquill.tei.generator import TEIGenerationError, generate_tei
from semquill.validation.explain import Explanation, explain
from semquill.validation.relaxng import SchemaError, validate_tei
from semquill.validation.result import Layer, TraceTarget, ValidationReport, ValidationResult
from semquill.validation.shape_inspect import ShapeDescription, describe_shape
from semquill.validation.shacl import SHACLExecutionError, validate_shacl
from semquill.validation.shapes import ShapesGraph


@dataclass(frozen=True)
class Diagnosis:
    """Read-only explanation of one current SHACL result."""

    result: ValidationResult
    shape: ShapeDescription
    explanation: Explanation | None  # None: only the original SHACL message applies
    repair: RepairGuidance


class Project:
    def __init__(
        self,
        source: SourceDocument,
        profile: TEIProfile,
        annotations: Iterable[Annotation] = (),
        mapping: SemanticMapping | None = None,
        shapes: ShapesGraph | None = None,
        records: Iterable[EntityRecord] = (),
        labels: Mapping[str, str] | None = None,
    ) -> None:
        """Existing annotations (e.g. reopened ones) keep their ids and are
        validated against source and profile like newly created ones.
        ``records`` are entity register entries (entities without mention).
        Derived artifacts always start MISSING and must be regenerated."""
        self._source = source
        self._profile = profile
        self._annotations = AnnotationSet(source, profile)
        for annotation in annotations:
            self._annotations.add(annotation)
        self._records = EntityRegister(profile)
        for record in records:
            self._check_free(record.id)
            self._records.add(record)
        # Visible names of entities: researcher-facing identification only,
        # keyed by entity (its identifier, or the id of its single mention). Never part
        # of TEI or RDF, so changing one changes no derived artifact.
        self._labels: dict[str, str] = {}
        for key, label in (labels or {}).items():
            self.set_label(key, label)
        self._tei: TEIDocument | None = None
        self._tei_report: ValidationReport | None = None
        self._mapping: SemanticMapping | None = None
        self._mapping_result: MappingResult | None = None
        self._shapes: ShapesGraph | None = None
        self._shacl_report: ValidationReport | None = None
        self.states = ArtifactStates()
        for a in (Artifact.SOURCE, Artifact.PROFILE, Artifact.ANNOTATIONS):
            self.states.changed(a)
        if mapping is not None:
            self.set_mapping(mapping)
        if shapes is not None:
            self.set_shapes(shapes)

    # --- inputs -----------------------------------------------------------
    @property
    def source(self) -> SourceDocument:
        return self._source

    @property
    def profile(self) -> TEIProfile:
        return self._profile

    def profile_conflicts(self, profile: TEIProfile) -> list[str]:
        """Why ``profile`` cannot replace the active one without changing the
        meaning of existing annotations (empty if it can)."""
        problems = []
        for a in self._annotations:
            where = f"annotation “{a.annotated_text(self._source)}” ({a.type})"
            try:
                new_rule = profile.rule_for_type(a.type)
            except ProfileError:
                problems.append(f"{where}: annotation type {a.type!r} is not in the new profile")
                continue
            old_rule = self._profile.rule_for_type(a.type)
            if new_rule.element != old_rule.element:
                problems.append(f"{where}: type {a.type!r} would change from "
                                f"<{old_rule.element}> to <{new_rule.element}>")
            if new_rule.construction != old_rule.construction:
                problems.append(f"{where}: type {a.type!r} would change its construction")
            if new_rule.fixed_attributes != old_rule.fixed_attributes:
                problems.append(f"{where}: type {a.type!r} would change its fixed TEI "
                                f"attributes {old_rule.fixed_attributes} → "
                                f"{new_rule.fixed_attributes}")
            problems.extend(f"{where}: {p}" for p in new_rule.check_properties(a.properties))
            if a.regularised is not None and not new_rule.regularised:
                problems.append(f"{where}: type {a.type!r} would no longer allow its "
                                f"regularised form “{a.regularised}”")
        for r in self._records:
            where = f"entity “{r.label}” ({r.type}, without mention)"
            try:
                new_rule = profile.rule_for_type(r.type)
            except ProfileError:
                problems.append(f"{where}: type {r.type!r} is not in the new profile")
                continue
            if new_rule.category != "entity":
                problems.append(f"{where}: type {r.type!r} is no longer an entity type")
            problems.extend(f"{where}: {p}" for p in new_rule.check_properties(r.properties))
        return problems

    def set_profile(self, profile: TEIProfile) -> None:
        """Replace the TEI profile. Refused (nothing changes) if any existing
        annotation would be dropped or reinterpreted; otherwise TEI and all
        downstream artifacts become stale as for any profile change."""
        if not isinstance(profile, TEIProfile):
            raise TypeError("profile must be a TEIProfile")
        problems = self.profile_conflicts(profile)
        if problems:
            raise ProfileError("the profile cannot be applied without changing existing "
                               "annotations:\n" + "\n".join(problems))
        annotations = AnnotationSet(self._source, profile)
        for a in self._annotations:
            annotations.add(a)
        register = EntityRegister(profile)
        for r in self._records:
            register.add(r)
        self._profile, self._annotations, self._records = profile, annotations, register
        self.states.changed(Artifact.PROFILE)

    @property
    def annotations(self) -> tuple[Annotation, ...]:
        return tuple(self._annotations)

    def annotation(self, annotation_id: str) -> Annotation:
        return self._annotations.get(annotation_id)

    def annotations_at(self, block_id: str, offset: int) -> list[Annotation]:
        return self._annotations.at(block_id, offset)

    def locate(self, trace: TraceTarget) -> Target | None:
        """Source span a validation trace points to, if it can be determined.

        Uses the span recorded by provenance when present, else the current
        annotation's target, else a whole block for block-level traces.
        Returns None rather than guessing.
        """
        if trace.source_target is not None:
            return trace.source_target
        if trace.kind == "annotation" and trace.id in self._annotations:
            return self._annotations.get(trace.id).target
        block_id = trace.id if trace.kind in ("block", "tei_node") else None
        if block_id is not None:
            try:
                block = self._source.block(block_id)
            except KeyError:
                return None
            return Target(block.id, 0, len(block.text))
        return None

    def origin(self, trace: TraceTarget) -> DocumentaryOrigin:
        """Structured documentary origin of a trace; unknown parts stay None."""
        target = self.locate(trace)
        passage = None
        if target is not None:
            try:
                passage = self._source.block(target.block_id).text[target.start:target.end]
            except (KeyError, IndexError):
                target = None
        annotation_id = annotation_type = label = None
        if trace.kind == "annotation" and trace.id in self._annotations:
            annotation = self._annotations.get(trace.id)
            annotation_id, annotation_type = annotation.id, annotation.type
            label = self._profile.rule_for_type(annotation.type).display_label
        element, node_id = None, trace.tei_node_id
        tei = self._tei if self.states.is_current(Artifact.TEI) else None
        if tei is not None:
            candidate = trace.tei_node_id or trace.id
            node = tei.node(candidate)
            if node is not None:
                element, node_id = etree.QName(node).localname, candidate
        selector = None
        if trace.mapping_rule_id and self._mapping is not None:
            try:
                selector = self._mapping.rule(trace.mapping_rule_id).selector
            except MappingError:
                selector = None
        return DocumentaryOrigin(trace, passage, target, annotation_id, annotation_type, label,
                                 element, node_id, trace.mapping_rule_id, trace.via, selector)

    def annotate(
        self, target: Target, type: str, properties: Mapping[str, str] | None = None,
        regularised: str | None = None,
    ) -> Annotation:
        annotation = self._annotations.create(target, type, properties,
                                              regularised=regularised)
        if annotation.id in self._records:  # practically impossible (uuid), never silent
            self._annotations.delete(annotation.id)
            raise AnnotationError(f"id {annotation.id!r} is already used by the register")
        self.states.changed(Artifact.ANNOTATIONS)
        return annotation

    # --- entity register (entities without mention, visible names) -------------------
    @property
    def records(self) -> tuple[EntityRecord, ...]:
        return tuple(self._records)

    def record(self, record_id: str) -> EntityRecord:
        return self._records.get(record_id)

    @property
    def labels(self) -> dict[str, str]:
        """entity key -> visible name (a copy)."""
        return dict(self._labels)

    def set_label(self, key: str, label: str | None) -> None:
        """Set (or, with None/empty, remove) the visible name of an entity."""
        if not isinstance(key, str) or not key:
            raise AnnotationError("a visible name needs the entity it names")
        if label is None or not label.strip():
            self._labels.pop(key, None)
            return
        if label != label.strip():
            raise AnnotationError("a visible name cannot start or end with spaces")
        self._labels[key] = label

    def crossing(self) -> list[tuple[str, str]]:
        """Pairs of annotations whose spans cross (kept; TEI uses the stand-off list)."""
        return self._annotations.crossing()

    def _check_free(self, xml_id: str) -> None:
        if xml_id in self._annotations or xml_id in self._records:
            raise AnnotationError(f"id {xml_id!r} is already used in the project")

    def add_record(self, type: str, label: str,
                   properties: Mapping[str, str] | None = None) -> EntityRecord:
        record = EntityRecord(new_record_id(), type, label, properties or {})
        self._check_free(record.id)
        record = self._records.add(record)
        self.states.changed(Artifact.ANNOTATIONS)
        return record

    def modify_record(self, record_id: str, **changes) -> EntityRecord:
        record = self._records.modify(record_id, **changes)
        self.states.changed(Artifact.ANNOTATIONS)
        return record

    def delete_record(self, record_id: str) -> EntityRecord:
        record = self._records.delete(record_id)
        self.states.changed(Artifact.ANNOTATIONS)
        return record

    def modify_annotation(self, annotation_id: str, **changes) -> Annotation:
        annotation = self._annotations.modify(annotation_id, **changes)
        self.states.changed(Artifact.ANNOTATIONS)
        return annotation

    def delete_annotation(self, annotation_id: str) -> Annotation:
        annotation = self._annotations.delete(annotation_id)
        self.states.changed(Artifact.ANNOTATIONS)
        return annotation

    @property
    def mapping(self) -> SemanticMapping | None:
        return self._mapping

    def set_mapping(self, mapping: SemanticMapping) -> None:
        """Replace the semantic mapping (edits produce new mapping values)."""
        if not isinstance(mapping, SemanticMapping):
            raise TypeError("mapping must be a SemanticMapping")
        self._mapping = mapping
        self.states.changed(Artifact.MAPPING)

    @property
    def shapes(self) -> ShapesGraph | None:
        return self._shapes

    def set_shapes(self, shapes: ShapesGraph) -> None:
        """Replace the SHACL shapes graph; only SHACL results become stale."""
        if not isinstance(shapes, ShapesGraph):
            raise TypeError("shapes must be a ShapesGraph")
        self._shapes = shapes
        self.states.changed(Artifact.SHAPES)

    # --- derived artifacts --------------------------------------------------
    def state(self, artifact: Artifact) -> ArtifactState:
        return self.states[artifact]

    def generate_tei(self) -> TEIDocument:
        try:
            self._tei = generate_tei(self._source, self._annotations, self._profile,
                                     self._records)
        except TEIGenerationError:
            self._tei = None
            self.states.mark_error(Artifact.TEI)
            raise
        self.states.mark_current(Artifact.TEI)
        return self._tei

    def validate_tei(self) -> ValidationReport:
        tei = self.tei
        try:
            self._tei_report = validate_tei(tei, self._profile.schema_path)
        except SchemaError:
            self._tei_report = None
            self.states.mark_error(Artifact.TEI_VALIDATION)
            raise
        self.states.mark_current(Artifact.TEI_VALIDATION)
        return self._tei_report

    def generate_rdf(self) -> MappingResult:
        """Run the mapping over the current TEI; RDF and provenance together."""
        tei = self.tei
        if self._mapping is None:
            raise StaleArtifactError("mapping is missing")
        try:
            self._mapping_result = execute_mapping(tei, self._mapping)
        except MappingExecutionError:
            self._mapping_result = None
            self.states.mark_error(Artifact.RDF)
            self.states.mark_error(Artifact.PROVENANCE)
            raise
        self.states.mark_current(Artifact.RDF)
        self.states.mark_current(Artifact.PROVENANCE)
        return self._mapping_result

    @property
    def rdf(self) -> Graph:
        """The generated RDF graph; raises unless it is current."""
        return self._current(Artifact.RDF, self._mapping_result).graph

    @property
    def provenance(self) -> ProvenanceStore:
        """Provenance of the current RDF; raises unless it is current."""
        return self._current(Artifact.PROVENANCE, self._mapping_result).provenance

    def validate_shacl(self) -> ValidationReport:
        """Validate the current RDF and trace each result through provenance.

        Non-conformance is a successful validation (state CURRENT, report
        ``conforms=False``); only a failure to run validation is an ERROR.
        """
        rdf, provenance = self.rdf, self.provenance
        if self._shapes is None:
            raise StaleArtifactError("shapes are missing")
        try:
            report = validate_shacl(rdf, self._shapes)
        except SHACLExecutionError:
            self._shacl_report = None
            self.states.mark_error(Artifact.SHACL_VALIDATION)
            raise
        self._shacl_report = trace_report(report, provenance)
        self.states.mark_current(Artifact.SHACL_VALIDATION)
        return self._shacl_report

    @property
    def shacl_report(self) -> ValidationReport:
        """The SHACL validation report; raises unless it is current."""
        return self._current(Artifact.SHACL_VALIDATION, self._shacl_report)

    def diagnose(self, result: ValidationResult) -> Diagnosis:
        """Shape, explanation and repair guidance for a result of the *current*
        SHACL report. Read-only: nothing in the project is changed."""
        report = self.shacl_report
        if result.layer is not Layer.SHACL or result not in report.results:
            raise ValueError("not a result of the current SHACL report")
        assert self._shapes is not None and self._mapping_result is not None
        shapes = self._shapes.graph
        shape = describe_shape(shapes, result.source_shape)
        texts = {self._annotations.get(t.id).annotated_text(self._source)
                 for t in result.trace_targets
                 if t.kind == "annotation" and t.id in self._annotations}
        label = texts.pop() if len(texts) == 1 else None
        repair = repair_guidance(result, self._mapping, self._mapping_result.provenance,
                                 {a.id: a for a in self._annotations}, self._profile)
        return Diagnosis(result, shape, explain(result, shape, shapes, label), repair)

    def verify_repair(self, candidate: RepairCandidate, original: ValidationResult,
                      value: str) -> VerifiedRepair | None:
        """Check, on the current RDF and SHACL report, that an edit setting
        ``candidate``'s attribute to ``value`` produced the mapped RDF value and
        that ``original`` is no longer reported. None if any part fails."""
        if candidate.annotation_id not in self._annotations:
            return None
        annotation = self._annotations.get(candidate.annotation_id)
        return verify_repair(candidate, original, value, annotation,
                             annotation.annotated_text(self._source), self.rdf,
                             self.provenance, self.shacl_report)

    @property
    def tei(self) -> TEIDocument:
        """The generated TEI; raises unless it reflects the current inputs."""
        return self._current(Artifact.TEI, self._tei)

    @property
    def tei_report(self) -> ValidationReport:
        """The TEI validation report; raises unless it is current."""
        return self._current(Artifact.TEI_VALIDATION, self._tei_report)

    def _current(self, artifact: Artifact, value):
        if not self.states.is_current(artifact) or value is None:
            raise StaleArtifactError(f"{artifact} is {self.states[artifact]}")
        return value
