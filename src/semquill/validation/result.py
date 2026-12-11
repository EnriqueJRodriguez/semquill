"""Common, layer-independent validation result representation."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from semquill.domain.annotation import Target


class Layer(StrEnum):
    TEI = "tei"
    SHACL = "shacl"


class Severity(StrEnum):
    VIOLATION = "violation"
    WARNING = "warning"
    INFO = "info"


@dataclass(frozen=True, slots=True)
class TraceTarget:
    """Where in the documentary layer a result points to.

    ``kind``/``id`` name the annotation (or block / TEI node when there is no
    annotation). The optional fields carry the full provenance chain used by
    semantic-layer results: the TEI node, the source span, the mapping rule
    and whether the trace came from a specific triple or only the resource.
    """

    kind: str  # "annotation" | "block" | "tei_node"
    id: str
    tei_node_id: str | None = None
    source_target: Target | None = None
    mapping_rule_id: str | None = None
    via: str | None = None  # "triple" | "resource"


@dataclass(frozen=True, slots=True)
class ValidationResult:
    layer: Layer
    severity: Severity
    message: str
    target: str | None  # TEI xml:id / XPath, or the SHACL focus node
    constraint: str | None = None  # Relax NG error type / sh:sourceConstraintComponent
    # The trace when it is unambiguous; ``trace_targets`` holds every candidate.
    trace_target: TraceTarget | None = None
    trace_targets: tuple[TraceTarget, ...] = ()
    # SHACL result terms (rdflib nodes), preserved as reported.
    focus_node: Any = None
    result_path: Any = None
    source_shape: Any = None
    value: Any = None
    severity_term: Any = None

    def __post_init__(self) -> None:
        targets = tuple(self.trace_targets)
        if self.trace_target is not None:
            if not targets:
                targets = (self.trace_target,)
            elif targets != (self.trace_target,):
                raise ValueError("trace_target must be the only element of trace_targets")
        elif len(targets) == 1:
            object.__setattr__(self, "trace_target", targets[0])
        object.__setattr__(self, "trace_targets", targets)


@dataclass(frozen=True, slots=True)
class ValidationReport:
    layer: Layer
    conforms: bool
    results: tuple[ValidationResult, ...] = field(default_factory=tuple)
