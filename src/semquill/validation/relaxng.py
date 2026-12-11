"""Relax NG validation of TEI, delegated to lxml, adapted to ValidationResult."""

from __future__ import annotations

from pathlib import Path

from lxml import etree

from semquill.tei.document import XML_ID, TEIDocument
from semquill.validation.result import (
    Layer,
    Severity,
    TraceTarget,
    ValidationReport,
    ValidationResult,
)


class SchemaError(ValueError):
    """The Relax NG schema cannot be loaded or compiled."""


def load_schema(path: str | Path) -> etree.RelaxNG:
    try:
        return etree.RelaxNG(etree.parse(str(path)))
    except (OSError, etree.XMLSyntaxError, etree.RelaxNGParseError) as exc:
        raise SchemaError(f"cannot load Relax NG schema {path}: {exc}") from exc


def validate_tei(doc: TEIDocument, schema_path: str | Path) -> ValidationReport:
    """Relax NG validation plus the intra-document pointer check (``@corresp``)."""
    from semquill.validation.pointers import check_pointers

    schema = load_schema(schema_path)
    conforms = schema.validate(doc.tree)
    results = tuple(_result(doc, entry) for entry in schema.error_log) + check_pointers(doc)
    return ValidationReport(Layer.TEI, conforms and not results, results)


def _result(doc: TEIDocument, entry) -> ValidationResult:
    target, trace = None, None
    node = _node_at(doc, entry.path)
    if node is not None:
        target = entry.path
        for el in (node, *node.iterancestors()):
            xml_id = el.get(XML_ID)
            if xml_id:
                target = xml_id
                trace = _trace(doc, xml_id)
                break
    return ValidationResult(
        layer=Layer.TEI,
        severity=Severity.VIOLATION,
        message=entry.message,
        target=target,
        constraint=entry.type_name,
        trace_target=trace,
    )


def _node_at(doc: TEIDocument, path: str | None):
    if not path:
        return None
    try:
        found = doc.tree.xpath(path)
    except etree.XPathError:
        return None
    return found[0] if found and isinstance(found[0], etree._Element) else None


def _trace(doc: TEIDocument, xml_id: str) -> TraceTarget | None:
    if (ann := doc.annotation_for_xml_id(xml_id)) is not None:
        return TraceTarget("annotation", ann)
    if (block := doc.block_for_xml_id(xml_id)) is not None:
        return TraceTarget("block", block)
    return None
