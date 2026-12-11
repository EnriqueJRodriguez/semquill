"""SourceView: real Qt cursor positions -> domain code-point targets."""

import pytest
from PySide6.QtGui import QTextCursor

from semquill.domain.annotation import Target
from semquill.domain.source import Block, BlockType, SourceDocument
from semquill.gui.source_view import SelectionError, SourceView

TEXTS = (
    "\U0001F600 Café Lorca \U0001F3AD Dalí",  # non-BMP before and between
    "line one\nlínea \U0001F600 two",  # multi-line block
    "plain ascii",
)


@pytest.fixture
def view(qapp):
    source = SourceDocument("d", "u.txt", "text/plain", "txt", "1", "sha256:0", tuple(
        Block(f"b{i + 1}", BlockType.PARAGRAPH, t, i) for i, t in enumerate(TEXTS)))
    v = SourceView()
    v.set_source(source)
    return v, source


def select_qt(view, start, end):
    cursor = QTextCursor(view.document())
    cursor.setPosition(start)
    cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
    view.setTextCursor(cursor)


def test_blocks_displayed_in_order(view):
    v, source = view
    doc = v.document()
    assert doc.blockCount() == 3
    assert [doc.findBlockByNumber(i).text().replace(" ", "\n") for i in range(3)] == list(TEXTS)


def test_qt_selection_after_emoji_maps_to_codepoints(view):
    v, _ = view
    # "Lorca": code points 7..12, but UTF-16 units 8..13 (emoji = 2 units)
    select_qt(v, 8, 13)
    assert v.selection_target() == Target("b1", 7, 12)
    assert TEXTS[0][7:12] == "Lorca"


def test_selection_spanning_emoji_and_after_second_emoji(view):
    v, _ = view
    select_qt(v, 0, 2)  # the first emoji alone
    assert v.selection_target() == Target("b1", 0, 1)
    dali = TEXTS[0].index("Dalí")  # after two non-BMP chars: +2 units
    select_qt(v, dali + 2, dali + 6)
    t = v.selection_target()
    assert TEXTS[0][t.start:t.end] == "Dalí"
    select_qt(v, 8, 16)  # "Lorca 🎭"
    t = v.selection_target()
    assert TEXTS[0][t.start:t.end] == "Lorca \U0001F3AD"


def test_selection_in_later_and_multiline_blocks(view):
    v, _ = view
    base = v.document().findBlockByNumber(1).position()
    word = TEXTS[1].index("two")  # after "\n" and an emoji: +1 unit
    select_qt(v, base + word + 1, base + word + 4)
    assert v.selection_target() == Target("b2", word, word + 3)
    select_qt(v, base + 5, base + 11)  # "one\nlí" spans the internal line break
    t = v.selection_target()
    assert TEXTS[1][t.start:t.end] == "one\nlí"


def test_select_target_round_trip(view):
    v, source = view
    for block in source.blocks:
        for start in range(len(block.text)):
            target = Target(block.id, start, len(block.text))
            v.select_target(target)
            assert v.selection_target() == target


def test_invalid_selections(view):
    v, _ = view
    with pytest.raises(SelectionError):
        v.selection_target()  # nothing selected
    base = v.document().findBlockByNumber(1).position()
    select_qt(v, 3, base + 2)
    with pytest.raises(SelectionError, match="paragraph"):
        v.selection_target()


def test_highlighting_does_not_modify_text(view):
    from semquill.domain.annotation import Annotation

    v, source = view
    before = v.toPlainText()
    anns = [Annotation("ann-a", Target("b1", 2, 12), "person"),
            Annotation("ann-b", Target("b1", 7, 12), "place"),  # nested
            Annotation("ann-c", Target("b2", 0, 4), "date")]
    v.set_annotations(anns)
    v.focus_target(Target("b1", 7, 12))
    assert v.toPlainText() == before
    assert len(v.extraSelections()) == 4  # 3 annotations + focus
    texts = [s.cursor.selectedText() for s in v.extraSelections()]
    assert texts[:3] == ["Café Lorca", "Lorca", "line"]
    assert v.isReadOnly()
