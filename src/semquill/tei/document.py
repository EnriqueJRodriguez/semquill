"""TEIDocument: a real lxml TEI tree plus its traceability maps."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from lxml import etree

from semquill.domain.annotation import Target

TEI_NS = "http://www.tei-c.org/ns/1.0"
XML_ID = "{http://www.w3.org/XML/1998/namespace}id"


def tei(local: str) -> str:
    return f"{{{TEI_NS}}}{local}"


def documentary_text(element: etree._Element) -> str:
    """The text of ``element`` as written: every text node except those inside a
    ``<reg>`` (a regularised form entered by the researcher, not a transcription)."""
    pieces: list[str] = []

    def walk(node: etree._Element) -> None:
        if node.text:
            pieces.append(node.text)
        for child in node:
            if isinstance(child.tag, str) and child.tag != tei("reg"):
                walk(child)
            if child.tail:
                pieces.append(child.tail)

    walk(element)
    return "".join(pieces)


def regularised_form(element: etree._Element) -> str | None:
    """The regularised form ``element`` itself carries: the text of the ``<reg>`` of a
    ``<choice>`` that is a child of ``element`` (None without one). Forms carried by
    nested elements belong to those elements."""
    for choice in element.iterchildren(tei("choice")):
        for reg in choice.iterchildren(tei("reg")):
            return "".join(reg.itertext())
    return None


@dataclass
class TEIDocument:
    tree: etree._ElementTree
    annotation_to_xml_id: dict[str, str]
    block_to_xml_id: dict[str, str]
    # Source span of each annotation: lets downstream layers trace a TEI node
    # to the source without consulting the annotation store.
    annotation_targets: dict[str, Target] = field(default_factory=dict)
    # Entity register entries: record id -> xml:id of its element in <back>.
    # They have no source span.
    record_to_xml_id: dict[str, str] = field(default_factory=dict)
    # Annotations placed in the stand-off list because their span crosses another.
    overlapping: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        self._xml_id_to_annotation = {v: k for k, v in self.annotation_to_xml_id.items()}
        self._xml_id_to_block = {v: k for k, v in self.block_to_xml_id.items()}
        self._xml_id_to_record = {v: k for k, v in self.record_to_xml_id.items()}

    @property
    def root(self) -> etree._Element:
        return self.tree.getroot()

    def node(self, xml_id: str) -> etree._Element | None:
        found = self.root.xpath("//*[@xml:id=$id]", id=xml_id)
        return found[0] if found else None

    def node_for_annotation(self, annotation_id: str) -> etree._Element | None:
        xml_id = self.annotation_to_xml_id.get(annotation_id)
        return self.node(xml_id) if xml_id else None

    def annotation_for_xml_id(self, xml_id: str) -> str | None:
        return self._xml_id_to_annotation.get(xml_id)

    def record_for_xml_id(self, xml_id: str) -> str | None:
        return self._xml_id_to_record.get(xml_id)

    def block_for_xml_id(self, xml_id: str) -> str | None:
        return self._xml_id_to_block.get(xml_id)

    def source_target_for_xml_id(self, xml_id: str) -> Target | None:
        annotation_id = self.annotation_for_xml_id(xml_id)
        return self.annotation_targets.get(annotation_id) if annotation_id else None

    def to_bytes(self, pretty: bool = True) -> bytes:
        return etree.tostring(
            self.tree, xml_declaration=True, encoding="UTF-8", pretty_print=pretty
        )

    def to_string(self) -> str:
        """Human-readable serialisation for inspection."""
        return self.to_bytes().decode("utf-8")

    def write(self, path: str | Path) -> None:
        """Export as a standalone, standard TEI XML file."""
        Path(path).write_bytes(self.to_bytes())
