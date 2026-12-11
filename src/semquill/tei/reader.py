"""Recover annotations from a TEI document, to verify what the TEI conserves.

A TEI file being well formed, valid against its schema and *conserving* the
annotations are three different properties. This reader serves the third: it
reads the elements of ``<text>`` back into records (type, attributes, text)
using only the profile — the element name and the attributes the profile fixes
for each type — and never the project's annotation store. Comparing the
associations of these records with the project's shows whether any entity,
mention, property, relation, link or value was lost or altered.

``<back>`` may hold two stand-off lists (see ``tei.generator``):

* ``div[@type="entities"]`` — the entity register: entries without passage
  (``place == "register"``, ``text`` = the visible name);
* ``div[@type="overlapping"]`` — annotations whose passage crosses another. The
  record's text is the passage *delimited by the two anchors in the body* (not
  the copy in ``<back>``); if the copy differs, or an anchor is missing, the
  record text says so and the comparison fails.

A regularised form (``<choice><orig/><reg/></choice>`` as the content of an
annotation element) is read into ``regularised``; the record text is the passage as
written (``<reg>`` text is never part of it).
"""

from __future__ import annotations

from dataclasses import dataclass

from lxml import etree

from semquill.domain.profile import TEIProfile
from semquill.tei.document import (TEI_NS, XML_ID, TEIDocument, documentary_text,
                                   regularised_form, tei)

TEXT, REGISTER_PLACE = "text", "register"


class TEIReadError(ValueError):
    """An element of the TEI cannot be read back as an annotation of the profile."""


@dataclass(frozen=True)
class TEIRecord:
    id: str  # xml:id (= annotation id for annotation elements)
    type: str
    properties: dict
    text: str
    element: str
    place: str = TEXT  # "text" (a passage of the source) | "register" (no passage)
    regularised: str | None = None  # the <reg> of the element's own <choice>


def _root(document) -> etree._Element:
    if isinstance(document, TEIDocument):
        return document.root
    return document.getroot() if isinstance(document, etree._ElementTree) else document


def read_records(document: TEIDocument | etree._ElementTree | etree._Element,
                 profile: TEIProfile) -> list[TEIRecord]:
    """Every annotation element of ``<text>``, in document order.

    An element is an annotation of type T when its name is T's element and it
    carries every attribute value the profile fixes for T. Elements that match
    no type or several types raise :class:`TEIReadError` (nothing is guessed)."""
    root = _root(document)
    by_element: dict[str, list] = {}
    for rule in profile.rules:
        by_element.setdefault(rule.element, []).append(rule)
    text = root.find(tei("text"))
    if text is None:
        raise TEIReadError("the TEI document has no <text>")
    anchors = _anchor_positions(text.find(tei("body")))
    records = []
    for element in text.iter():
        if not isinstance(element.tag, str) or not element.tag.startswith(f"{{{TEI_NS}}}"):
            continue
        local = etree.QName(element).localname
        rules = by_element.get(local)
        if not rules:
            continue  # block structure (body, p, head, list, item, back, div, anchor)
        matching = [r for r in rules if all(element.get(name) == value
                                            for name, value in r.fixed_attributes.items())]
        xml_id = element.get(XML_ID) or ""
        if len(matching) != 1:
            what = "no" if not matching else "more than one"
            raise TEIReadError(f"<{local} xml:id={xml_id!r}> matches {what} annotation type "
                               "of the profile")
        rule = matching[0]
        fixed = rule.fixed_attributes
        properties = {name: value for name, value in element.attrib.items()
                      if name != XML_ID and name not in fixed}
        content, place = documentary_text(element), TEXT
        division = _division(element)
        if division == "entities":
            place = REGISTER_PLACE
        elif division == "overlapping":
            content = _anchored(element, content, anchors)
        records.append(TEIRecord(xml_id, rule.annotation_type, properties, content, local,
                                 place, regularised_form(element)))
    return records


def _division(element: etree._Element) -> str | None:
    """The @type of the <back><div> containing ``element`` (None in the body)."""
    for ancestor in element.iterancestors(tei("div")):
        parent = ancestor.getparent()
        if parent is not None and parent.tag == tei("back"):
            return ancestor.get("type")
    return None


def _anchor_positions(body) -> dict[str, tuple[str, int]]:
    """anchor xml:id -> (text of its block, offset of the anchor in that text)."""
    out: dict[str, tuple[str, int]] = {}
    if body is None:
        return out
    for block in body.iter(tei("p"), tei("head"), tei("item")):
        pieces: list[str] = []
        found: dict[str, int] = {}

        def walk(node):
            if node.tag == tei("anchor") and node.get(XML_ID):
                found[node.get(XML_ID)] = sum(len(p) for p in pieces)
            if node.text:
                pieces.append(node.text)
            for child in node:
                if child.tag != tei("reg"):  # a regularised form is not source text
                    walk(child)
                if child.tail:
                    pieces.append(child.tail)

        walk(block)
        text = "".join(pieces)
        out.update({key: (text, offset) for key, offset in found.items()})
    return out


def _anchored(element: etree._Element, copy: str, anchors: dict) -> str:
    item = element.getparent()
    pointers = (item.get("corresp") or "").split() if item is not None else []
    if len(pointers) != 2 or not all(p.startswith("#") for p in pointers):
        return f"⚠ no anchors for {copy!r}"
    start, end = (anchors.get(p[1:]) for p in pointers)
    if start is None or end is None or start[0] != end[0] or start[1] > end[1]:
        return f"⚠ anchors of {copy!r} not found in one paragraph"
    passage = start[0][start[1]:end[1]]
    return passage if passage == copy else f"⚠ copy {copy!r} differs from passage {passage!r}"
