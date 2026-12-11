"""Profile editor layout: fits the screen, keeps its actions reachable, and gives
the attribute table room and keyboard/mouse navigation (minimal and typed schema)."""

from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from semquill.gui.profile_editor import ATTRIBUTE_ROWS, NAME, OFFER

EXAMPLE = Path(__file__).parents[2] / "tests" / "fixtures" / "typed-references"


@pytest.fixture(params=["minimal", "typed"])
def editor(request, window, tmp_path):
    letter = tmp_path / "letter.txt"
    letter.write_bytes((EXAMPLE / "letter.txt").read_bytes())
    window.new_project_from_txt(letter)
    if request.param == "typed":
        assert window.import_profile_package(EXAMPLE / "typed-references.zip")
    e = window.profile_editor()
    e.select_type("person-mention" if request.param == "typed" else "person")
    e.show()
    QApplication.processEvents()
    yield e
    e.close()
    e.deleteLater()


def settle(dialog, width, height):
    dialog.resize(width, height)
    QApplication.processEvents()


def inside(widget, dialog) -> bool:
    """The widget is shown and lies completely within the dialog."""
    top_left = widget.mapTo(dialog, QPoint(0, 0))
    rect = widget.rect().translated(top_left)
    return widget.isVisible() and dialog.rect().contains(rect)


def test_opens_within_the_available_screen(editor):
    available = editor.screen().availableGeometry()
    assert editor.width() <= available.width() and editor.height() <= available.height()
    assert editor.minimumWidth() <= available.width()
    assert editor.minimumHeight() <= available.height()


def test_attribute_table_has_room_for_several_rows(editor):
    table = editor.attributes
    rows = ATTRIBUTE_ROWS * table.verticalHeader().defaultSectionSize()
    assert table.minimumHeight() >= table.horizontalHeader().height() + rows
    assert table.height() >= table.minimumHeight()
    for row in range(table.rowCount()):  # one line per attribute, not tall wrapped rows
        assert table.rowHeight(row) <= 2 * table.verticalHeader().defaultSectionSize()


def test_attribute_table_receives_extra_height(editor):
    settle(editor, 900, 600)
    small = editor.attributes.height()
    settle(editor, 900, 1100)
    assert editor.attributes.height() > small


def test_every_attribute_row_is_reachable(editor):
    table = editor.attributes
    editor.scroll_area.ensureWidgetVisible(table)
    for row in range(table.rowCount()):
        index = table.model().index(row, NAME)
        table.scrollTo(index)
        assert table.viewport().rect().intersects(table.visualRect(index))
        assert table.item(row, NAME).text().startswith("@")


def test_small_window_scrolls_and_keeps_the_actions_visible(editor):
    settle(editor, 640, 480)
    for button in (editor.apply_button, editor.validate_button, editor.export_button):
        assert inside(button, editor)
    bar = editor.scroll_area.verticalScrollBar()
    assert bar.maximum() > 0  # content scrolls instead of being clipped
    editor.scroll_area.ensureWidgetVisible(editor.attributes)
    assert not editor.attributes.visibleRegion().isEmpty()
    bar.setValue(0)
    viewport = editor.scroll_area.viewport()
    centre = QPointF(viewport.rect().center())
    wheel = QWheelEvent(centre, viewport.mapToGlobal(centre), QPoint(0, 0), QPoint(0, -120),
                        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                        Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(viewport, wheel)
    assert bar.value() > 0  # the mouse wheel scrolls the dialog content


def test_large_window_needs_no_scrolling(editor):
    settle(editor, 1100, 1000)
    assert editor.scroll_area.verticalScrollBar().maximum() == 0


def test_keyboard_moves_between_rows_and_toggles_offer(editor):
    table = editor.attributes
    assert table.rowCount() == 2
    table.setFocus()
    table.setCurrentCell(0, OFFER)
    QTest.keyClick(table, Qt.Key.Key_Down)
    assert table.currentRow() == 1
    name = table.item(1, NAME).text().lstrip("@")
    offered = table.item(1, OFFER).checkState() == Qt.CheckState.Checked
    QTest.keyClick(table, Qt.Key.Key_Space)
    assert (table.item(1, OFFER).checkState() == Qt.CheckState.Checked) is not offered
    rule = editor.rules[editor.types.currentRow()]
    assert (rule.attribute(name) is not None) is not offered  # the edit reached the draft
