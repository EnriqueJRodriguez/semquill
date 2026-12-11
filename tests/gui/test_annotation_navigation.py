"""Leaving edit mode without a "New annotation" button: Esc and a click on empty
table space use the same safe transition as a type change (typed
references). Unapplied edits are protected by the discard confirmation."""

from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton

from semquill.gui.annotation_panel import CREATE, EDIT

from .conftest import select

EXAMPLE = Path(__file__).parents[2] / "tests" / "fixtures" / "typed-references"


class Questions(list):
    """Discard questions the panel asked; ``answer`` is the user's reply."""

    answer = True

    def __call__(self, question: str) -> bool:
        self.append(question)
        return self.answer


@pytest.fixture
def typed(window, tmp_path):
    """Typed-reference letter, typed profile, Clara (person) and Toledo (place); Clara selected."""
    letter = tmp_path / "letter.txt"
    letter.write_bytes((EXAMPLE / "letter.txt").read_bytes())
    window.new_project_from_txt(letter)
    assert window.import_profile_package(EXAMPLE / "typed-references.zip")
    select(window, 1, "Toledo")
    window.annotate_selection("place-mention", {"ref": "#toledo"})
    select(window, 0, "Clara")
    window.annotate_selection("person-mention", {"ref": "#clara"})
    window.resize(1200, 900)
    window.show()
    QApplication.processEvents()
    assert window.annotation_panel.selected_id() == clara(window).id
    return window


@pytest.fixture
def asked(typed):
    questions = Questions()
    typed.annotation_panel.confirm_discard = questions
    return questions


def clara(w):
    return next(a for a in w.project.annotations if a.type == "person-mention")


def toledo(w):
    return next(a for a in w.project.annotations if a.type == "place-mention")


def escape(widget):
    widget.setFocus()
    QTest.keyClick(widget, Qt.Key.Key_Escape)


def empty_point(table) -> QPoint:
    """A point of the table viewport below the last row."""
    last = table.rowCount() - 1
    bottom = table.rowViewportPosition(last) + table.rowHeight(last)
    point = QPoint(10, (bottom + table.viewport().height()) // 2)
    assert point.y() > bottom and not table.indexAt(point).isValid()
    return point


def click_empty(table):
    QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=empty_point(table))


def assert_new_person_mode(panel):
    assert panel.mode == CREATE and panel.selected_id() is None
    assert panel.current_type() == "person-mention"  # the type is kept
    assert panel.form.values() == {} and panel.form.input("ref").text() == ""  # no stale @ref
    assert "@type = person" in panel.form.fixed_label("type").text()
    assert panel.properties_box.title() == "Properties — new annotation"


def test_new_annotation_button_is_gone(typed):
    panel = typed.annotation_panel
    assert not hasattr(panel, "new_button")
    texts = {b.text() for b in panel.findChildren(QPushButton)}
    # Preview RDF is always offered; the rename button exists only for entity types of a
    # categorised profile, and this legacy profile has none
    assert texts == {"Annotate selection", "Apply properties", "Delete annotation",
                     "Preview RDF"}
    assert "Esc" in panel.mode_label.text()


def test_escape_from_clean_edit_mode(typed, asked):
    panel = typed.annotation_panel
    escape(panel.table)
    assert asked == []
    assert_new_person_mode(panel)


def test_escape_from_dirty_edit_mode_discarding(typed, asked):
    panel = typed.annotation_panel
    before = clara(typed)
    field = panel.form.input("ref")
    field.setText("#clara-edited")
    escape(field)  # Esc while typing in the property field
    assert len(asked) == 1 and "“Clara”" in asked[0]
    assert_new_person_mode(panel)
    assert clara(typed) == before  # nothing applied


def test_escape_from_dirty_edit_mode_keeping_the_edits(typed, asked):
    panel = typed.annotation_panel
    panel.form.input("ref").setText("#clara-edited")
    asked.answer = False
    escape(panel.table)
    assert panel.mode == EDIT and panel.selected_id() == clara(typed).id
    assert panel.current_type() == "person-mention"
    assert panel.form.input("ref").text() == "#clara-edited"


def test_escape_in_create_mode_does_nothing(typed, asked):
    panel = typed.annotation_panel
    assert panel.leave_edit_mode()
    panel.form.input("ref").setText("#draft")
    escape(panel.form.input("ref"))
    assert asked == [] and panel.mode == CREATE
    assert panel.form.input("ref").text() == "#draft"


def test_empty_table_click_from_clean_edit_mode(typed, asked):
    panel = typed.annotation_panel
    click_empty(panel.table)
    assert asked == []
    assert_new_person_mode(panel)


def test_empty_table_click_from_dirty_edit_mode(typed, asked):
    panel = typed.annotation_panel
    before = clara(typed)
    panel.form.input("ref").setText("#clara-edited")
    asked.answer = False
    click_empty(panel.table)
    assert len(asked) == 1
    assert panel.mode == EDIT and panel.selected_id() == before.id
    assert panel.form.input("ref").text() == "#clara-edited"
    asked.answer = True
    click_empty(panel.table)
    assert len(asked) == 2
    assert_new_person_mode(panel)
    assert clara(typed) == before


def test_empty_table_click_in_create_mode_keeps_the_draft(typed, asked):
    panel = typed.annotation_panel
    assert panel.leave_edit_mode()
    panel.form.input("ref").setText("#draft")
    click_empty(panel.table)
    assert asked == [] and panel.mode == CREATE
    assert panel.form.input("ref").text() == "#draft"


def test_clicking_a_row_selects_it_for_editing(typed):
    panel = typed.annotation_panel
    assert panel.leave_edit_mode()
    row = panel._ids.index(toledo(typed).id)
    rect = panel.table.visualRect(panel.table.model().index(row, 1))
    QTest.mouseClick(panel.table.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
    assert panel.mode == EDIT and panel.selected_id() == toledo(typed).id
    assert panel.form.values() == {"ref": "#toledo"}
    assert "@type = place" in panel.form.fixed_label("type").text()


def test_headers_scrollbars_and_arrow_keys_do_not_deselect(typed, asked):
    panel = typed.annotation_panel
    table = panel.table
    panel.form.input("ref").setText("#clara-edited")
    header = table.horizontalHeader()
    QTest.mouseClick(header.viewport(), Qt.MouseButton.LeftButton,
                     pos=QPoint(header.sectionViewportPosition(0) + 5, header.height() // 2))
    table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
    QApplication.processEvents()
    bar = table.verticalScrollBar()
    QTest.mouseClick(bar, Qt.MouseButton.LeftButton, pos=bar.rect().center())
    assert asked == [] and panel.mode == EDIT and panel.selected_id() == clara(typed).id
    assert panel.form.input("ref").text() == "#clara-edited"
    asked.answer = False
    table.setFocus()
    QTest.keyClick(table, Qt.Key.Key_Down)  # moving to another row asks; declined
    assert len(asked) == 1 and panel.selected_id() == clara(typed).id
    assert panel.form.input("ref").text() == "#clara-edited"


def test_clicking_another_row_with_unapplied_edits_asks_once(typed, asked):
    panel = typed.annotation_panel
    panel.form.input("ref").setText("#clara-edited")
    row = panel._ids.index(toledo(typed).id)
    rect = panel.table.visualRect(panel.table.model().index(row, 1))
    asked.answer = False
    QTest.mouseClick(panel.table.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
    assert len(asked) == 1 and panel.selected_id() == clara(typed).id
    assert panel.form.input("ref").text() == "#clara-edited"
    asked.answer = True
    QTest.mouseClick(panel.table.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
    assert len(asked) == 2 and panel.selected_id() == toledo(typed).id
    assert panel.form.values() == {"ref": "#toledo"}
    assert dict(clara(typed).properties) == {"ref": "#clara"}


def test_ctrl_click_deselection_uses_the_same_confirmation(typed, asked):
    panel = typed.annotation_panel
    panel.form.input("ref").setText("#clara-edited")
    row = panel._ids.index(clara(typed).id)
    rect = panel.table.visualRect(panel.table.model().index(row, 1))
    asked.answer = False
    QTest.mouseClick(panel.table.viewport(), Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.ControlModifier, rect.center())
    assert len(asked) == 1 and panel.mode == EDIT and panel.selected_id() == clara(typed).id
    assert panel.form.input("ref").text() == "#clara-edited"


def test_escape_closes_an_open_combobox_without_leaving_edit_mode(typed, asked):
    panel = typed.annotation_panel
    panel.form.input("ref").setText("#clara-edited")
    panel.type_combo.showPopup()
    QApplication.processEvents()
    popup = panel.type_combo.view()
    assert popup.isVisible()
    QTest.keyClick(popup, Qt.Key.Key_Escape)
    QApplication.processEvents()
    assert not popup.isVisible()
    assert asked == [] and panel.mode == EDIT
    assert panel.current_type() == "person-mention"
    assert panel.form.input("ref").text() == "#clara-edited"


def test_escape_in_a_modal_dialog_only_closes_the_dialog(typed, asked):
    panel = typed.annotation_panel
    box = QMessageBox(QMessageBox.Icon.Question, "Question", "Continue?",
                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, typed)
    box.setWindowModality(Qt.WindowModality.ApplicationModal)
    box.show()
    QApplication.processEvents()
    QTest.keyClick(box, Qt.Key.Key_Escape)
    QApplication.processEvents()
    assert not box.isVisible()
    assert asked == [] and panel.mode == EDIT and panel.selected_id() == clara(typed).id
    box.deleteLater()


def test_another_annotation_of_the_same_type_without_touching_the_selector(typed, asked):
    panel = typed.annotation_panel
    escape(panel.table)
    assert_new_person_mode(panel)
    panel.form.input("ref").setText("#antonio")
    select(typed, 2, "Antonio")
    panel.annotate_button.click()
    antonio = next(a for a in typed.project.annotations
                   if a.annotated_text(typed.project.source) == "Antonio")
    assert antonio.type == "person-mention" and dict(antonio.properties) == {"ref": "#antonio"}
    assert dict(clara(typed).properties) == {"ref": "#clara"}
    assert asked == []
    assert panel.mode == EDIT and panel.selected_id() == antonio.id


def test_type_switch_still_confirms_and_never_retypes(typed, asked):
    panel = typed.annotation_panel
    before = clara(typed)
    panel.form.input("ref").setText("#clara-edited")
    asked.answer = False
    panel.type_combo.setCurrentIndex(panel.type_combo.findData("place-mention"))
    assert len(asked) == 1 and panel.mode == EDIT
    assert panel.current_type() == "person-mention"
    asked.answer = True
    panel.type_combo.setCurrentIndex(panel.type_combo.findData("place-mention"))
    assert panel.mode == CREATE and panel.form.values() == {}
    assert "@type = place" in panel.form.fixed_label("type").text()
    assert clara(typed) == before


def test_apply_changes_only_the_selected_annotation(typed, asked):
    panel = typed.annotation_panel
    other = toledo(typed)
    panel.form.input("ref").setText("#clara-b")
    panel.apply_button.click()
    assert dict(clara(typed).properties) == {"ref": "#clara-b"}
    assert typed.project.annotation(other.id) == other
    escape(panel.table)  # applied: nothing to discard
    assert asked == [] and panel.mode == CREATE


def test_retyping_the_stored_value_is_not_an_unapplied_edit(typed, asked):
    panel = typed.annotation_panel
    panel.form.input("ref").setText("#other")
    panel.form.input("ref").setText("#clara")  # back to the stored value
    assert not panel.unapplied()
    click_empty(panel.table)
    assert asked == [] and panel.mode == CREATE
