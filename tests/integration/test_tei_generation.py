"""Boundary: source + annotations + profile -> TEI."""

import pytest
from lxml import etree

from semquill.domain.annotation import Annotation, AnnotationSet, Target
from semquill.domain.source import Block, BlockType, SourceDocument
from semquill.profiles.loader import builtin_profile
from semquill.tei.document import TEI_NS, XML_ID
from semquill.tei.generator import TEIGenerationError, generate_tei

NS = {"t": TEI_NS}


@pytest.fixture
def profile():
    return builtin_profile()


@pytest.fixture
def annotated(source, profile):
    anns = AnnotationSet(source, profile)
    ada = anns.create(Target("b1", 0, 12), "person", {"ref": "https://example.org/ada"})
    babbage = anns.create(Target("b1", 22, 37), "person")
    london = anns.create(Target("b2", 0, 6), "place")
    year = anns.create(Target("b2", 8, 12), "date", {"when": "1843"})
    return anns, dict(ada=ada, babbage=babbage, london=london, year=year)


def body_blocks(doc):
    return doc.root.xpath("t:text/t:body//*[self::t:p or self::t:head or self::t:item]", namespaces=NS)


def test_preserves_block_text_and_order(source, annotated, profile):
    anns, _ = annotated
    doc = generate_tei(source, anns, profile)
    blocks = body_blocks(doc)
    assert [b.get(XML_ID) for b in blocks] == ["b1", "b2"]
    assert ["".join(b.itertext()) for b in blocks] == [b.text for b in source.blocks]


def test_annotations_become_profile_elements_with_attributes(source, annotated, profile):
    anns, a = annotated
    doc = generate_tei(source, anns, profile)
    ada = doc.node_for_annotation(a["ada"].id)
    assert etree.QName(ada).localname == "persName"
    assert ada.text == "Ada Lovelace"
    assert ada.get("ref") == "https://example.org/ada"
    year = doc.node_for_annotation(a["year"].id)
    assert etree.QName(year).localname == "date" and year.get("when") == "1843"
    assert etree.QName(doc.node_for_annotation(a["london"].id)).localname == "placeName"


def test_xml_ids_are_stable_and_traceable(source, annotated, profile):
    anns, a = annotated
    first = generate_tei(source, anns, profile)
    anns.modify(a["babbage"].id, properties={"ref": "https://example.org/babbage"})
    second = generate_tei(source, anns, profile)
    assert first.annotation_to_xml_id == second.annotation_to_xml_id
    for ann in anns:
        xml_id = second.annotation_to_xml_id[ann.id]
        assert second.annotation_for_xml_id(xml_id) == ann.id
        node = second.node(xml_id)
        assert "".join(node.itertext()) == ann.annotated_text(source)
    assert second.block_for_xml_id("b2") == "b2"
    assert second.annotation_for_xml_id("b2") is None


def test_nested_annotations(source, profile):
    anns = AnnotationSet(source, profile)
    outer = anns.create(Target("b2", 0, 12), "place")
    inner = anns.create(Target("b2", 8, 12), "date")
    doc = generate_tei(source, anns, profile)
    node = doc.node_for_annotation(inner.id)
    assert node.getparent() is doc.node_for_annotation(outer.id)
    assert "".join(body_blocks(doc)[1].itertext()) == "London, 1843."


def test_heading_and_list_items(profile):
    src = SourceDocument("d", "x.txt", "text/plain", "t", "1", "sha256:0", (
        Block("h", BlockType.HEADING, "Title", 0),
        Block("i1", BlockType.LIST_ITEM, "one", 1),
        Block("i2", BlockType.LIST_ITEM, "two", 2),
        Block("p", BlockType.PARAGRAPH, "para", 3),
    ))
    doc = generate_tei(src, [], profile)
    body = doc.root.find("t:text/t:body", NS)
    assert [etree.QName(c).localname for c in body] == ["head", "list", "p"]
    assert [i.text for i in body[1]] == ["one", "two"]


def test_export_is_standard_reparseable_xml(source, annotated, profile, tmp_path):
    anns, a = annotated
    doc = generate_tei(source, anns, profile)
    out = tmp_path / "out.xml"
    doc.write(out)
    assert out.read_bytes().startswith(b"<?xml version='1.0' encoding='UTF-8'?>")
    reparsed = etree.parse(str(out))
    assert reparsed.getroot().tag == f"{{{TEI_NS}}}TEI"
    node = reparsed.xpath("//*[@xml:id=$id]", id=a["ada"].id)[0]
    assert node.text == "Ada Lovelace"
    assert "Ada Lovelace" in doc.to_string()


def test_header_records_source(source, profile):
    doc = generate_tei(source, [], profile)
    desc = doc.root.findtext("t:teiHeader/t:fileDesc/t:sourceDesc/t:p", namespaces=NS)
    assert source.checksum in desc


def test_rejects_unknown_type_and_unknown_block(source, profile):
    with pytest.raises(TEIGenerationError):
        generate_tei(source, [Annotation("ann-x", Target("b1", 0, 3), "ghost")], profile)
    with pytest.raises(TEIGenerationError):
        generate_tei(source, [Annotation("ann-c", Target("zz", 0, 1), "person")], profile)


def test_crossing_spans_are_written_stand_off_with_anchors(source, profile):
    # a crossing span is not an error; the second span is delimited by anchors and written in <back>.
    crossing = [
        Annotation("ann-a", Target("b1", 0, 8), "person"),
        Annotation("ann-b", Target("b1", 4, 12), "person"),
    ]
    doc = generate_tei(source, crossing, profile)
    root = etree.fromstring(doc.to_bytes())  # well formed
    body = root.find(f".//{{{TEI_NS}}}body")
    assert "".join(body.find(f"{{{TEI_NS}}}p").itertext()) == source.blocks[0].text
    assert [a.get(XML_ID) for a in body.iter(f"{{{TEI_NS}}}anchor")] == [
        "ann-b.start", "ann-b.end"]
    item = root.find(f".//{{{TEI_NS}}}back/{{{TEI_NS}}}div[@type='overlapping']//"
                     f"{{{TEI_NS}}}item")
    assert item.get("corresp") == "#ann-b.start #ann-b.end"
    assert item[0].get(XML_ID) == "ann-b" and item[0].text == source.blocks[0].text[4:12]
    assert doc.overlapping == ("ann-b",)
    assert doc.source_target_for_xml_id("ann-b") == Target("b1", 4, 12)


def test_generation_does_not_modify_source(source, annotated, profile):
    anns, _ = annotated
    before = source.blocks
    generate_tei(source, anns, profile)
    assert source.blocks == before


def test_tei_node_traces_to_source_target(source, annotated, profile):
    anns, a = annotated
    doc = generate_tei(source, anns, profile)
    for ann in anns:
        xml_id = doc.annotation_to_xml_id[ann.id]
        assert doc.source_target_for_xml_id(xml_id) == ann.target
    assert doc.source_target_for_xml_id("b1") is None  # block: no fabricated span
    assert doc.source_target_for_xml_id("nope") is None
