"""Generate TEI from source + annotations + profile."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePath
from typing import Iterable

from lxml import etree

from semquill.domain.annotation import Annotation, EntityRecord, Target
from semquill.domain.profile import ProfileError, TEIProfile
from semquill.domain.source import Block, BlockType, SourceDocument
from semquill.tei.document import TEI_NS, XML_ID, TEIDocument, tei

BLOCK_ELEMENTS = {
    BlockType.PARAGRAPH: "p",
    BlockType.HEADING: "head",
    BlockType.LIST_ITEM: "item",
}


REGISTER, OVERLAPPING = "entities", "overlapping"  # <back><div @type>


class TEIGenerationError(ValueError):
    """Annotations cannot be serialised as TEI under the given profile."""


@dataclass(frozen=True)
class _Anchor:
    """A zero-width marker (``<anchor/>``) at one position of a block."""

    id: str
    target: Target


def anchor_ids(annotation_id: str) -> tuple[str, str]:
    """xml:ids of the anchors delimiting a passage placed in the stand-off list."""
    return f"{annotation_id}.start", f"{annotation_id}.end"


def split_inline(annotations: list[Annotation]) -> tuple[list[Annotation], list[Annotation]]:
    """Annotations of one block that nest (inline) and those that cross them.

    Deterministic: in document order (start, longest first, id), an annotation is
    inline unless it crosses one already kept inline."""
    inline, overlapping = [], []
    for a in sorted(annotations, key=lambda a: (a.target.start, -a.target.end, a.id)):
        (overlapping if any(a.target.crosses(b.target) for b in inline) else inline).append(a)
    return inline, overlapping


def generate_tei(
    source: SourceDocument, annotations: Iterable[Annotation], profile: TEIProfile,
    records: Iterable[EntityRecord] = (),
) -> TEIDocument:
    """Build a TEI document.

    Block text is reproduced exactly; each annotation becomes the element
    its profile rule names, with its properties as attributes and its
    annotation id as ``xml:id`` (stable across regenerations). Blocks keep
    their block id as ``xml:id``.

    An annotation with a regularised form (contract 4) wraps its content in
    ``<choice><orig>…</orig><reg>…</reg></choice>``: ``<orig>`` holds the passage as
    written, with any nested annotations, and ``<reg>`` the form entered by the
    researcher. The transcription is never altered.

    Annotations whose span crosses another (not nestable in XML) are kept: their
    passage is delimited in the body by two ``<anchor/>`` elements and the
    annotation element, with a copy of the passage, is written in
    ``<back><div type="overlapping">``. Entity register entries (entities without
    mention) are written in ``<back><div type="entities">`` with their visible name.
    Without either, the document is exactly as before (no ``<back>``).
    """
    by_block: dict[str, list[Annotation]] = {}
    for a in annotations:
        by_block.setdefault(a.target.block_id, []).append(a)
    records = list(records)
    unknown = set(by_block) - {b.id for b in source.blocks}
    if unknown:
        raise TEIGenerationError(f"annotations target unknown blocks: {sorted(unknown)}")

    root = etree.Element(tei("TEI"), nsmap={None: TEI_NS})
    _header(root, source)
    body = etree.SubElement(etree.SubElement(root, tei("text")), tei("body"))

    annotation_ids: dict[str, str] = {}
    targets = {a.id: a.target for anns in by_block.values() for a in anns}
    block_ids: dict[str, str] = {}
    current_list = None
    overlapping: list[tuple[Block, Annotation]] = []
    for block in source.blocks:
        if block.type is BlockType.LIST_ITEM:
            if current_list is None:
                current_list = etree.SubElement(body, tei("list"))
            parent = current_list
        else:
            current_list = None
            parent = body
        el = etree.SubElement(parent, tei(BLOCK_ELEMENTS[block.type]))
        el.set(XML_ID, block.id)
        block_ids[block.id] = block.id
        _check_spans(block, by_block.get(block.id, []))
        inline, crossing = split_inline(by_block.get(block.id, []))
        markers = [_Anchor(i, Target(block.id, pos, pos)) for a in crossing
                   for i, pos in zip(anchor_ids(a.id), (a.target.start, a.target.end))]
        items = sorted(inline + markers, key=lambda a: (a.target.start, -a.target.end,
                                                        isinstance(a, _Anchor), a.id))
        _fill(el, block.text, 0, len(block.text), items, profile, annotation_ids)
        overlapping += [(block, a) for a in crossing]

    record_ids: dict[str, str] = {}
    if records or overlapping:
        back = etree.SubElement(body.getparent(), tei("back"))
        if records:
            items_el = _list(back, REGISTER)
            for r in records:
                item = etree.SubElement(items_el, tei("item"))
                _element(item, r.id, _rule_for(r, profile), r.properties).text = r.label
                record_ids[r.id] = r.id
        if overlapping:
            items_el = _list(back, OVERLAPPING)
            for block, a in overlapping:
                item = etree.SubElement(items_el, tei("item"))
                item.set("corresp", " ".join(f"#{i}" for i in anchor_ids(a.id)))
                child = _element(item, a.id, _rule_for(a, profile), a.properties)
                _content(child, a).text = block.text[a.target.start:a.target.end]
                annotation_ids[a.id] = a.id

    return TEIDocument(etree.ElementTree(root), annotation_ids, block_ids, targets,
                       record_ids, tuple(a.id for _, a in overlapping))


def _list(back: etree._Element, kind: str) -> etree._Element:
    div = etree.SubElement(back, tei("div"))
    div.set("type", kind)
    return etree.SubElement(div, tei("list"))


def _element(parent: etree._Element, xml_id: str, rule, properties) -> etree._Element:
    child = etree.SubElement(parent, tei(rule.element))
    child.set(XML_ID, xml_id)
    for name, value in rule.fixed_attributes.items():
        child.set(name, value)  # profile-fixed values first, deterministically
    for name, value in properties.items():
        child.set(name, str(value))
    return child


def _content(element: etree._Element, a: Annotation) -> etree._Element:
    """Where the passage of ``a`` is written: the element itself, or the ``<orig>`` of a
    ``<choice>`` whose ``<reg>`` holds the regularised form."""
    if a.regularised is None:
        return element
    choice = etree.SubElement(element, tei("choice"))
    orig = etree.SubElement(choice, tei("orig"))
    etree.SubElement(choice, tei("reg")).text = a.regularised
    return orig


def _header(root: etree._Element, source: SourceDocument) -> None:
    file_desc = etree.SubElement(etree.SubElement(root, tei("teiHeader")), tei("fileDesc"))
    title_stmt = etree.SubElement(file_desc, tei("titleStmt"))
    etree.SubElement(title_stmt, tei("title")).text = PurePath(source.original_file).name
    etree.SubElement(etree.SubElement(file_desc, tei("publicationStmt")), tei("p")).text = (
        "Unpublished."
    )
    etree.SubElement(etree.SubElement(file_desc, tei("sourceDesc")), tei("p")).text = (
        f"Encoded from {PurePath(source.original_file).name} "
        f"({source.media_type}, {source.checksum})."
    )


def _check_spans(block: Block, anns: list[Annotation]) -> None:
    for a in anns:
        t = a.target
        if not (0 <= t.start < t.end <= len(block.text)):
            raise TEIGenerationError(f"annotation {a.id!r} span outside block {block.id!r}")


def _append_text(parent: etree._Element, last: etree._Element | None, text: str) -> None:
    if not text:
        return
    if last is None:
        parent.text = (parent.text or "") + text
    else:
        last.tail = (last.tail or "") + text


def _fill(parent, text, start, end, anns, profile, annotation_ids) -> None:
    """Render text[start:end] into parent; ``anns`` are sorted and nest inside it."""
    cursor, last, i = start, None, 0
    while i < len(anns):
        a = anns[i]
        if isinstance(a, _Anchor):
            _append_text(parent, last, text[cursor : a.target.start])
            last = etree.SubElement(parent, tei("anchor"))
            last.set(XML_ID, a.id)
            cursor, i = a.target.start, i + 1
            continue
        j = i + 1
        while j < len(anns) and anns[j].target.end <= a.target.end:
            j += 1  # anns[i+1:j] are contained in a
        _append_text(parent, last, text[cursor : a.target.start])
        child = _element(parent, a.id, _rule_for(a, profile), a.properties)
        annotation_ids[a.id] = a.id
        _fill(_content(child, a), text, a.target.start, a.target.end, anns[i + 1 : j], profile,
              annotation_ids)
        last, cursor, i = child, a.target.end, j
    _append_text(parent, last, text[cursor:end])


def _rule_for(a: Annotation | EntityRecord, profile: TEIProfile):
    try:
        rule = profile.rule(a.profile_rule_id) if a.profile_rule_id else profile.rule_for_type(a.type)
    except ProfileError as exc:
        raise TEIGenerationError(f"annotation {a.id!r}: {exc}") from None
    if rule.annotation_type != a.type:
        raise TEIGenerationError(
            f"annotation {a.id!r}: type {a.type!r} does not match rule {rule.id!r}"
        )
    return rule
