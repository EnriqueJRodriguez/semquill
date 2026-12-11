"""Structured description of a validation result's documentary origin.

Built only from a ``TraceTarget`` produced by provenance (or Relax NG error
location), the project's annotations, the source and — when it is current —
the TEI document. Fields that cannot be established are None; nothing is
reconstructed or guessed.
"""

from __future__ import annotations

from dataclasses import dataclass

from semquill.domain.annotation import Target
from semquill.validation.result import TraceTarget


@dataclass(frozen=True, slots=True)
class DocumentaryOrigin:
    trace: TraceTarget  # the provenance record it was built from, unchanged
    passage: str | None  # source text of the located span
    source_target: Target | None
    annotation_id: str | None
    annotation_type: str | None
    annotation_label: str | None  # profile label of the annotation type
    tei_element: str | None  # local name of the TEI node, from the current TEI
    tei_node_id: str | None
    mapping_rule_id: str | None
    via: str | None  # "triple" | "resource" | None (not a semantic-layer trace)
    mapping_selector: str | None = None  # e.g. rs[@type="person"], from the active mapping
