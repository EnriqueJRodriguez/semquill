"""Date entities, visible names and the manually entered normalised date in the
workspace (offscreen widget tests; not a manual session)."""

from pathlib import Path

import pytest

from semquill.domain.annotation import EntityRecord
from semquill.project import semantic as sem

from .conftest import select

ROOT = Path(__file__).parents[2]
MCKG = ROOT / "evaluation" / "reference-materials"
PROFILE = ROOT / "configurations" / "mckg" / "mckg-profile.zip"
DATE_TEXT = ("veynte e nueve días de mayo, era de mille e trezientos e ochaenta e seys "
             "annos")


@pytest.fixture
def d93(window, tmp_path):
    path = tmp_path / "D93.txt"
    path.write_bytes((MCKG / "D93.txt").read_bytes())
    assert window.new_semantic_project(path, PROFILE), window.messages
    return window


def create_date(w, name="Fecha del documento"):
    select(w, 0, DATE_TEXT)
    w.open_entity_form()
    form = w.context.entity_form
    form.type_combo.setCurrentIndex(form.type_combo.findData("date"))
    form.name_edit.setText(name)
    form.create_button.click()
    assert w.messages == [], w.messages
    return sem.model(w.project).entity(w._entity_key)


def test_a_date_with_a_visible_name_is_one_entity_and_no_integrity_error(d93):
    w = d93
    date = create_date(w)
    assert w.explorer.list.count() == 1
    assert "Fecha del documento" in w.explorer.list.item(0).text()
    assert "1 mention" in w.explorer.list.item(0).text()
    assert "Annotations: consistent" in w.status_line.text()
    card = w.context.card
    assert card.title.text() == "Fecha del documento" and "1 mention" in card.subtitle.text()
    assert card.properties_list.item(0).text() == "Normalised date: not defined"
    card.name_edit.setText("Fecha (renamed)")
    card.rename_button.click()
    assert w.explorer.list.count() == 1 and w.project.records == ()  # no new identity


def test_normalised_date_entered_edited_and_removed_from_the_card(d93):
    w = d93
    date = create_date(w)
    card = w.context.card
    card.properties_list.itemClicked.emit(card.properties_list.item(0))
    editor = w.context.properties
    assert w.context.operation() == 1 and editor.form.isVisibleTo(w.context.properties)
    assert editor.owner.key() == date.key  # a Date has no identifier: still the owner
    assert editor.type_combo.currentText() == "Normalised date"
    assert editor.passage_label.text() == f"the mention “{DATE_TEXT}”"
    assert editor.normalised.value() == ""  # nothing proposed
    assert not editor.save_button.isEnabled() and "never filled in" in editor.hint.text()
    editor.normalised.line.setText("1348-02-30")
    assert not editor.save_button.isEnabled() and "not a calendar date" in editor.hint.text()
    editor.normalised.line.setText("1348-05-29")
    editor.save_button.click()
    assert w.messages == []
    assert w.project.annotation(date.mentions[0]).properties == {"when": "1348-05-29"}
    assert card.properties_list.item(0).text().startswith("Normalised date: 1348-05-29")
    assert w.last_status.startswith("Normalised date: 1348-05-29")
    w.open_property_form(date.key, preferred_type="value:when")
    assert editor.normalised.value() == "1348-05-29" and editor.clear_button.isVisibleTo(
        editor.form)
    editor.normalised.line.setText("1348-05-28")
    editor.save_button.click()
    assert sem.entity_values(w.project, date.key)[0].value == "1348-05-28"
    w.open_property_form(date.key, preferred_type="value:when")
    editor.clear_button.click()
    assert sem.entity_values(w.project, date.key)[0].value is None
    assert card.properties_list.item(0).text() == "Normalised date: not defined"


def test_events_without_properties_show_relations_first(d93):
    w = d93
    w.open_entity_form_without_mention()
    form = w.context.entity_form
    form.type_combo.setCurrentIndex(form.type_combo.findData("compensation"))
    form.name_edit.setText("Compensation (D93)")
    form.create_button.click()
    card = w.context.card
    heading, plist, add = card.sections["Properties"]
    assert heading.isHidden() and plist.isHidden() and add.isHidden()
    assert card.add_relation_button.font().bold() and card.add_relation_button.isDefault()
    # a person has properties: the section is shown
    select(w, 0, "Alffonso Ferrándiz")
    w.open_entity_form()
    form.type_combo.setCurrentIndex(form.type_combo.findData("person"))
    form.create_button.click()
    assert not card.sections["Properties"][0].isHidden()
    assert not card.add_relation_button.font().bold()


def test_editing_the_normalised_value_of_an_existing_property(window, tmp_path):
    path = tmp_path / "letter.txt"
    path.write_text("La venta se hizo el 12 de marzo de 1250.", encoding="utf-8")
    window.new_semantic_project(path)  # basic profile: Date is a property with a value
    window.open_entity_form_without_mention()
    form = window.context.entity_form
    form.name_edit.setText("The sale")
    form.create_button.click()
    event = sem.model(window.project).entities[0]
    select(window, 0, "12 de marzo de 1250")
    window.open_property_form(event.key)
    editor = window.context.properties
    editor.type_combo.setCurrentIndex(editor.type_combo.findData("date"))
    editor.normalised.line.setText("1250-03-12")
    editor.save_button.click()
    (date,) = window.project.annotations
    window.show_operation(1)
    editor.select(date.id)
    editor.list.itemClicked.emit(editor.list.currentItem())
    assert editor.form_title.text() == "Edit property" and editor.edit_id == date.id
    assert not editor.owner.isEnabled() and editor.normalised.value() == "1250-03-12"
    editor.normalised.line.setText("1250")
    editor.save_button.click()
    assert window.project.annotation(date.id).properties["when"] == "1250"
    assert window.project.annotation(date.id).target == date.target  # passage unchanged


def test_repair_of_earlier_visible_name_entries_is_explicit_with_a_backup(d93, tmp_path):
    w = d93
    date = create_date(w, name=DATE_TEXT)  # no label
    w.project._records.add(EntityRecord("ent-a", "date", "Fecha del documento", {}))
    w.refresh()
    assert "1 error" in w.status_line.text()
    assert w.save_project_to(tmp_path / "proj")
    asked = []
    w.confirm = lambda title, question: asked.append(question) or True
    assert w.repair_labels() == 1
    assert "becomes the visible name" in asked[0] and "backup" in asked[0]
    assert (w.last_backup / "annotations.json").is_file()
    assert w.project.records == () and w.project.labels == {date.key: "Fecha del documento"}
    assert "Annotations: consistent" in w.status_line.text()
