import re

import pytest

from semquill.domain.annotation import (
    Annotation,
    AnnotationError,
    AnnotationSet,
    Target,
    new_annotation_id,
)

NCNAME = re.compile(r"^[A-Za-z_][\w.\-]*$")


def test_create_selects_span_and_preserves_text_invariant(source):
    anns = AnnotationSet(source)
    a = anns.create(Target("b1", 0, 12), "person", {"ref": "#ada"})
    block = source.block("b1")
    assert block.text[a.target.start : a.target.end] == a.annotated_text(source) == "Ada Lovelace"


def test_ids_are_unique_ncnames():
    ids = {new_annotation_id() for _ in range(500)}
    assert len(ids) == 500
    assert all(NCNAME.match(i) for i in ids)


def test_duplicate_id_rejected(source):
    anns = AnnotationSet(source)
    anns.add(Annotation("ann-1", Target("b1", 0, 3), "person"))
    with pytest.raises(AnnotationError):
        anns.add(Annotation("ann-1", Target("b1", 4, 12), "person"))


@pytest.mark.parametrize(
    "target",
    [Target("b9", 0, 1), Target("b1", 5, 5), Target("b1", 6, 2), Target("b1", -1, 2), Target("b2", 0, 99)],
)
def test_invalid_targets_rejected(source, target):
    with pytest.raises(AnnotationError):
        AnnotationSet(source).create(target, "person")


def test_nested_and_crossing_spans_are_kept(source):
    # the semantic model does not refuse a crossing span
    # because inline XML cannot nest it; the TEI generator writes it stand-off and
    # the export report states whether the schema accepts that.
    anns = AnnotationSet(source)
    person = anns.create(Target("b1", 0, 12), "person")
    anns.create(Target("b1", 0, 3), "forename")  # nested
    crossing = anns.create(Target("b1", 4, 20), "x")  # crosses [0:12]
    anns.create(Target("b2", 0, 6), "place")  # other block never conflicts
    assert len(anns) == 4
    assert anns.crossing() == [tuple(sorted((person.id, crossing.id)))]


def test_modify_keeps_id_and_revalidates(source):
    anns = AnnotationSet(source)
    a = anns.create(Target("b1", 0, 3), "person")
    b = anns.modify(a.id, target=Target("b1", 0, 12), properties={"ref": "#ada"})
    assert b.id == a.id
    assert anns.get(a.id).properties == {"ref": "#ada"}
    with pytest.raises(AnnotationError):
        anns.modify(a.id, id="other")
    with pytest.raises(AnnotationError):
        anns.modify(a.id, target=Target("b1", 0, 999))
    assert anns.get(a.id) == b  # failed modify leaves annotation unchanged


def test_delete(source):
    anns = AnnotationSet(source)
    a = anns.create(Target("b1", 0, 3), "person")
    anns.delete(a.id)
    assert a.id not in anns
    with pytest.raises(AnnotationError):
        anns.delete(a.id)


def test_properties_are_read_only(source):
    a = AnnotationSet(source).create(Target("b1", 0, 3), "person", {"ref": "#ada"})
    with pytest.raises(TypeError):
        a.properties["ref"] = "#x"


def test_annotations_never_modify_source(source):
    before = source.blocks
    anns = AnnotationSet(source)
    a = anns.create(Target("b1", 0, 3), "person")
    anns.modify(a.id, type="place")
    anns.delete(a.id)
    assert source.blocks == before


def test_source_position_to_annotations(source):
    anns = AnnotationSet(source)
    outer = anns.create(Target("b1", 0, 12), "person")
    inner = anns.create(Target("b1", 4, 12), "surname")
    assert anns.at("b1", 5) == [outer, inner]
    assert anns.at("b1", 0) == [outer]
    assert anns.at("b1", 12) == []
    assert anns.at("b2", 0) == []


@pytest.mark.parametrize("bad_id", ["1abc", "has space", "", "a:b"])
def test_ids_must_be_valid_xml_ids(source, bad_id):
    with pytest.raises(AnnotationError):
        AnnotationSet(source).add(Annotation(bad_id, Target("b1", 0, 3), "person"))
