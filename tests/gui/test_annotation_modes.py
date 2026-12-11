"""Annotation panel create/edit modes: the Type combobox and the property form
always describe the same context, and nothing is carried over or applied to the
wrong annotation (typed references and the built-in profile)."""

from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from semquill.gui.annotation_panel import CREATE, EDIT

from .conftest import select

EXAMPLE = Path(__file__).parents[2] / "tests" / "fixtures" / "typed-references"


@pytest.fixture
def typed(window, tmp_path):
    """The typed-reference letter with the typed-reference profile; Clara annotated as a person."""
    letter = tmp_path / "letter.txt"
    letter.write_bytes((EXAMPLE / "letter.txt").read_bytes())
    window.new_project_from_txt(letter)
    assert window.import_profile_package(EXAMPLE / "typed-references.zip")
    select(window, 0, "Clara")
    window.annotate_selection("person-mention", {"ref": "#clara"})
    assert window.annotation_panel.leave_edit_mode()  # back to create mode
    return window


class Questions(list):
    """Discard questions the panel asked; ``answer`` is the user's reply."""

    answer = True

    def __call__(self, question: str) -> bool:
        self.append(question)
        return self.answer


@pytest.fixture
def asked(window):
    questions = Questions()
    window.annotation_panel.confirm_discard = questions
    return questions


def choose(panel, type_id):
    panel.type_combo.setCurrentIndex(panel.type_combo.findData(type_id))


def clara(w):
    return next(a for a in w.project.annotations if a.type == "person-mention")


def editable(panel):
    return sorted(panel.form._inputs)


def test_type_change_before_creation_refreshes_fixed_type_immediately(typed):
    panel = typed.annotation_panel
    assert panel.mode == CREATE and panel.selected_id() is None
    choose(panel, "place-mention")
    assert "@type = place" in panel.form.fixed_label("type").text()
    assert editable(panel) == ["ref"] and panel.form.values() == {}
    assert panel.properties_box.title() == "Properties — new annotation"
    assert "New annotation" in panel.mode_label.text() and "Place mention" in panel.mode_label.text()
    choose(panel, "person-mention")
    assert "@type = person" in panel.form.fixed_label("type").text()
    assert "Person mention" in panel.mode_label.text()
    assert not panel.apply_button.isEnabled()  # nothing to apply to in create mode


def test_values_typed_for_a_new_annotation_are_not_carried_to_another_type(typed, asked):
    panel = typed.annotation_panel
    panel.form.input("ref").setText("#toledo")
    choose(panel, "place-mention")  # discard confirmed
    assert len(asked) == 1 and "new annotation" in asked[0]
    assert panel.form.input("ref").text() == ""
    assert "@type = place" in panel.form.fixed_label("type").text()


def test_declining_keeps_the_new_annotation_values_and_type(typed, asked):
    panel = typed.annotation_panel
    panel.form.input("ref").setText("#toledo")
    asked.answer = False
    choose(panel, "place-mention")
    assert panel.current_type() == "person-mention"
    assert panel.form.input("ref").text() == "#toledo"
    assert "@type = person" in panel.form.fixed_label("type").text()


def test_new_annotation_uses_the_form_of_the_chosen_type(typed, asked):
    panel = typed.annotation_panel
    choose(panel, "place-mention")
    panel.form.input("ref").setText("#toledo")
    select(typed, 1, "Toledo")
    panel.annotate_button.click()
    toledo = next(a for a in typed.project.annotations if a.type == "place-mention")
    assert dict(toledo.properties) == {"ref": "#toledo"}
    assert asked == []  # the values were used, not discarded
    assert panel.mode == EDIT and panel.selected_id() == toledo.id
    assert '<rs xml:id="' in typed.project.generate_tei().to_string()


def test_selecting_an_existing_annotation_shows_its_own_type_and_values(typed):
    panel = typed.annotation_panel
    choose(panel, "place-mention")
    assert panel.select(clara(typed).id)
    assert panel.mode == EDIT
    assert panel.current_type() == "person-mention"  # combobox follows the annotation
    assert "@type = person" in panel.form.fixed_label("type").text()
    assert panel.form.values() == {"ref": "#clara"}
    assert panel.properties_box.title() == "Properties — selected annotation"
    assert "“Clara”" in panel.mode_label.text() and "only this annotation" in panel.mode_label.text()
    assert panel.apply_button.isEnabled()


def test_choosing_another_type_leaves_edit_mode_without_changing_the_annotation(typed, asked):
    panel = typed.annotation_panel
    before = clara(typed)
    panel.select(before.id)
    choose(panel, "place-mention")
    assert asked == []  # nothing had been edited
    assert panel.mode == CREATE and panel.selected_id() is None
    assert panel.form.values() == {}  # @ref of Clara is not shown for the new annotation
    assert "@type = place" in panel.form.fixed_label("type").text()
    assert not panel.apply_button.isEnabled()
    assert clara(typed) == before  # neither retyped nor overwritten


def test_unapplied_edits_are_never_applied_elsewhere(typed, asked):
    panel = typed.annotation_panel
    before = clara(typed)
    panel.select(before.id)
    panel.form.input("ref").setText("#clara-changed")
    asked.answer = False
    choose(panel, "place-mention")  # declined: still editing Clara
    assert "“Clara”" in asked[0]
    assert panel.mode == EDIT and panel.selected_id() == before.id
    assert panel.current_type() == "person-mention"
    assert panel.form.input("ref").text() == "#clara-changed"
    asked.answer = True
    choose(panel, "place-mention")  # discarded
    assert panel.mode == CREATE and panel.form.values() == {}
    assert clara(typed) == before


def test_apply_changes_only_the_selected_annotation(typed):
    panel = typed.annotation_panel
    select(typed, 1, "Toledo")
    typed.annotate_selection("place-mention", {"ref": "#toledo"})
    toledo = next(a for a in typed.project.annotations if a.type == "place-mention")
    panel.select(clara(typed).id)
    panel.form.input("ref").setText("#clara-b")
    panel.apply_button.click()
    assert dict(clara(typed).properties) == {"ref": "#clara-b"}
    assert typed.project.annotation(toledo.id) == toledo
    assert panel.mode == EDIT and panel.form.values() == {"ref": "#clara-b"}
    assert not panel.unapplied()


def test_unapplied_edits_survive_a_refresh_of_the_same_annotation(typed, asked):
    panel = typed.annotation_panel
    panel.select(clara(typed).id)
    panel.form.input("ref").setText("#draft")
    typed.load_mapping_file(EXAMPLE / "mapping.json")  # refreshes the window
    assert panel.selected_id() == clara(typed).id
    assert panel.form.input("ref").text() == "#draft" and panel.unapplied()
    assert asked == []


def test_selecting_another_annotation_asks_and_can_keep_the_edits(typed, asked):
    panel = typed.annotation_panel
    select(typed, 1, "Toledo")
    typed.annotate_selection("place-mention", {"ref": "#toledo"})
    toledo = next(a for a in typed.project.annotations if a.type == "place-mention")
    panel.select(clara(typed).id)
    panel.form.input("ref").setText("#draft")
    asked.answer = False
    assert not panel.select(toledo.id)
    assert panel.selected_id() == clara(typed).id and panel.form.input("ref").text() == "#draft"
    asked.answer = True
    assert panel.select(toledo.id)
    assert panel.current_type() == "place-mention" and panel.form.values() == {"ref": "#toledo"}
    assert dict(clara(typed).properties) == {"ref": "#clara"}


def test_annotating_while_editing_asks_and_never_copies_values(typed, asked):
    panel = typed.annotation_panel
    panel.select(clara(typed).id)
    panel.form.input("ref").setText("#draft")
    select(typed, 1, "Toledo")
    asked.answer = False
    panel.annotate_button.click()
    assert len(typed.project.annotations) == 1  # declined: nothing created
    asked.answer = True
    select(typed, 1, "Toledo")
    panel.annotate_button.click()
    created = [a for a in typed.project.annotations if a.id != clara(typed).id]
    assert len(created) == 1 and dict(created[0].properties) == {}  # Clara's values not copied
    assert dict(clara(typed).properties) == {"ref": "#clara"}


def test_clearing_the_selection_enters_create_mode(typed):
    panel = typed.annotation_panel
    panel.select(clara(typed).id)
    assert panel.leave_edit_mode()
    assert panel.mode == CREATE and panel.selected_id() is None
    assert panel.current_type() == "person-mention" and panel.form.values() == {}
    assert not panel.apply_button.isEnabled() and not panel.delete_button.isEnabled()


def test_deleting_the_selected_annotation_returns_to_create_mode(typed, asked):
    panel = typed.annotation_panel
    panel.select(clara(typed).id)
    panel.form.input("ref").setText("#draft")
    panel.delete_button.click()
    assert typed.project.annotations == ()
    assert asked == []  # deletion was already confirmed; nothing to apply to
    assert panel.mode == CREATE and panel.form.values() == {}
    assert "New annotation" in panel.mode_label.text()


def test_types_with_different_and_without_fixed_attributes(lorca):
    panel = lorca.annotation_panel
    expected = {"person": ["ref", "when"], "date": ["when"], "place": ["ref"]}
    for type_id, fields in expected.items():
        choose(panel, type_id)
        assert editable(panel) == fields and panel.form.values() == {}
        assert panel.form._fixed == {}  # the built-in profile fixes nothing
    select(lorca, 0, "Federico García Lorca")
    lorca.annotate_selection("person", {"ref": "#lorca", "when": "1898"})
    choose(panel, "date")
    assert panel.mode == CREATE and editable(panel) == ["when"]
    assert panel.form.values() == {}  # 1898 belonged to the person annotation


def test_profile_switch_keeps_type_and_form_consistent(typed):
    panel = typed.annotation_panel
    panel.select(clara(typed).id)
    editor = typed.profile_editor()
    editor.select_type("person-mention")
    editor.type_label_edit.setText("Person referred to")
    editor._commit()
    editor.id_edit.setText("typed-references-relabelled")
    assert editor.apply() and typed.apply_profile(editor.result_profile)
    assert panel.mode == EDIT and panel.selected_id() == clara(typed).id
    assert panel.current_type() == "person-mention"
    assert panel.type_combo.currentText() == "Person referred to <rs>"
    assert panel.form.values() == {"ref": "#clara"}
    assert "@type = person" in panel.form.fixed_label("type").text()
    editor.deleteLater()


def test_save_and_reopen_start_in_a_consistent_create_mode(typed, tmp_path):
    panel = typed.annotation_panel
    choose(panel, "place-mention")
    assert typed.save_project_to(tmp_path / "project")
    typed.open_project_dir(tmp_path / "project")
    assert panel.mode == CREATE and panel.selected_id() is None
    rule = typed.project.profile.rule_for_type(panel.current_type())
    assert f"@type = {rule.attribute('type').fixed}" in panel.form.fixed_label("type").text()
    assert panel.form.values() == {}
    assert panel.select(clara(typed).id)
    assert panel.current_type() == "person-mention" and panel.form.values() == {"ref": "#clara"}


def test_keyboard_changes_type_and_returns_to_create_mode(typed):
    panel = typed.annotation_panel
    typed.show()
    panel.select(clara(typed).id)
    panel.table.setFocus()
    QTest.keyClick(panel.table, Qt.Key.Key_Escape)
    assert panel.mode == CREATE
    panel.type_combo.setFocus()
    QTest.keyClick(panel.type_combo, Qt.Key.Key_Down)
    assert panel.current_type() == "place-mention"
    assert "@type = place" in panel.form.fixed_label("type").text()
    QTest.keyClick(panel.type_combo, Qt.Key.Key_Up)
    assert "@type = person" in panel.form.fixed_label("type").text()
    assert panel.form.label("ref").buddy() is panel.form.input("ref")  # Alt+mnemonic target
