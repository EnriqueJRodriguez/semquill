"""Resolve semantic-layer validation results to their documentary origin.

Algorithm for one SHACL result:

1. If the result names an existing offending triple — a predicate path
   (an IRI), a value, and ``(focus, path, value)`` has triple provenance —
   trace through *every* derivation of that triple (``via="triple"``).
2. Otherwise fall back to *every* resource-level derivation of the focus
   node (``via="resource"``). Missing-property violations always take this
   route: there is no triple to trace.
3. If neither exists the result keeps no trace target; it is never dropped
   and no location is invented.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from rdflib import URIRef

from semquill.provenance.store import ProvenanceStore, ResourceProvenance, TripleProvenance
from semquill.validation.result import TraceTarget, ValidationReport, ValidationResult


def trace_result(result: ValidationResult, provenance: ProvenanceStore) -> tuple[TraceTarget, ...]:
    focus = result.focus_node
    if focus is None:
        return ()
    if isinstance(result.result_path, URIRef) and result.value is not None:
        records = provenance.for_triple((focus, result.result_path, result.value))
        if records:
            return _targets(records, "triple")
    return _targets(provenance.for_resource(focus), "resource")


def trace_report(report: ValidationReport, provenance: ProvenanceStore) -> ValidationReport:
    return replace(report, results=tuple(
        replace(r, trace_target=None, trace_targets=trace_result(r, provenance))
        for r in report.results
    ))


def _targets(records: tuple[ResourceProvenance | TripleProvenance, ...],
             via: str) -> tuple[TraceTarget, ...]:
    targets: list[TraceTarget] = []
    for rec in records:
        target = TraceTarget(
            kind="annotation" if rec.annotation_id else "tei_node",
            id=rec.annotation_id or rec.tei_node_id,
            tei_node_id=rec.tei_node_id,
            source_target=rec.source_target,
            mapping_rule_id=rec.mapping_rule_id,
            via=via,
        )
        if target not in targets:
            targets.append(target)
    return tuple(targets)


@dataclass(frozen=True, slots=True)
class Traceability:
    """How many distinct generated triples have at least one recorded derivation.

    Recorded provenance (mapping rule + TEI node, and the annotation when there is
    one) is what counts — not direct textual evidence: a triple derived from an entity
    without mention is traceable through its annotation and rule."""

    total: int
    traced: int
    untraced: tuple  # triples with no recorded derivation
    multiple: int  # triples with more than one derivation

    @property
    def percent(self) -> float | None:
        return None if self.total == 0 else self.traced * 100 / self.total

    @property
    def complete(self) -> bool:
        return self.total > 0 and self.traced == self.total


def traceability(graph, provenance: ProvenanceStore) -> Traceability:
    """Count, over the distinct triples of ``graph``, those with recorded provenance."""
    triples = set(graph)
    untraced, multiple = [], 0
    for triple in triples:
        n = len(provenance.for_triple(triple))
        if n == 0:
            untraced.append(triple)
        elif n > 1:
            multiple += 1
    untraced.sort(key=lambda t: tuple(str(x) for x in t))
    return Traceability(len(triples), len(triples) - len(untraced), tuple(untraced), multiple)
