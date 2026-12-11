"""Intra-document pointer check for TEI (complements Relax NG).

Relax NG types ``@corresp`` as a list of ``anyURI``, so it cannot check that a
pointer names an element of the document. The application reads these
attributes as links between annotations; every pointer must be
``#xml:id`` of an element inside ``<text>``. External pointers are reported
too: their target cannot be checked or traced inside the project.
"""

from __future__ import annotations

from semquill.profiles.capabilities import POINTER_ATTRIBUTES
from semquill.tei.document import XML_ID, TEIDocument, tei
from semquill.validation.result import Layer, Severity, TraceTarget, ValidationResult

CONSTRAINT = "pointer"


def check_pointers(doc: TEIDocument) -> tuple[ValidationResult, ...]:
    elements = list(doc.root.iterfind(f".//{tei('text')}//*"))
    ids = {el.get(XML_ID) for el in elements if el.get(XML_ID)}
    results = []
    for el in elements:
        for attribute in POINTER_ATTRIBUTES:
            raw = el.get(attribute)
            if raw is None:
                continue
            source_id = el.get(XML_ID)
            for pointer in raw.split():
                if not pointer.startswith("#") or len(pointer) == 1:
                    problem = "is not a '#id' pointer to an annotation of this document"
                elif pointer[1:] not in ids:
                    problem = "points to no element of this document (was the annotation deleted?)"
                else:
                    continue
                ann = doc.annotation_for_xml_id(source_id) if source_id else None
                results.append(ValidationResult(
                    layer=Layer.TEI, severity=Severity.VIOLATION,
                    message=f"@{attribute} value {pointer!r} {problem}",
                    target=source_id, constraint=CONSTRAINT,
                    trace_target=TraceTarget("annotation", ann) if ann else None))
    return tuple(results)
