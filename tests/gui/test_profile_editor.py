"""Profile editor: duplicate, customise within the contract, protect annotations."""

import json
import zipfile

import pytest

from semquill.domain.artifacts import Artifact as A
from semquill.domain.artifacts import ArtifactState as S

from .test_main_window import NAME, annotate


@pytest.fixture
def editor(lorca):
    e = lorca.profile_editor()
    yield e
    e.deleteLater()


def test_duplicate_starts_from_the_active_profile(lorca, editor):
    assert editor.id_edit.text() == "tei-minimal-custom"
    assert "(customised)" in editor.label_edit.text()
    assert [r.id for r in editor.rules] == ["person", "place", "organisation", "date"]
    assert editor.types.item(0).text().startswith("Personal name  <persName>")
    assert lorca.project.profile.id == "tei-minimal"  # nothing applied yet


def test_only_catalogue_elements_and_attributes_are_selectable(editor):
    assert editor.available_elements() == ["persName", "placeName", "orgName", "date"]
    unavailable = editor.unavailable_elements()
    assert "critical apparatus" in unavailable["app"]
    assert "empty or milestone" in unavailable["pb"]
    assert "correspDesc" in unavailable
    constructions = [editor.construction_combo.itemData(i)
                     for i in range(editor.construction_combo.count())]
    assert constructions[0] == "inline-span" and "apparatus" in constructions
    model = editor.construction_combo.model()
    assert not model.item(constructions.index("apparatus")).isEnabled()
    editor.select_type("place")
    assert editor.attribute_names() == ["ref"]  # @when is not offered on <placeName>
    with pytest.raises(KeyError):
        editor.set_attribute("when", True)


def test_rename_describe_add_configure_and_remove(editor):
    editor.select_type("person")
    editor.type_label_edit.setText("Correspondent")
    editor.type_description_edit.setText("Name of a person appearing in the letter")
    editor._commit()
    added = editor.add_type("Letter date", "date")
    assert added.id == "letter-date" and editor.rules[-1].element == "date"
    editor.set_attribute("when", True, required=True)
    assert editor.rules[-1].attributes[0].required
    assert '<date xml:id="example" when="1902-03-12">' in editor.preview_view.toPlainText()
    assert "valid against the profile's schema" in editor.preview_status.text()
    editor.select_type("organisation")
    assert editor.remove_type()
    profile = editor.profile()
    assert [r.display_label for r in profile.rules] == [
        "Correspondent", "Place name", "Date", "Letter date"]
    assert profile.rule("person").description == "Name of a person appearing in the letter"


def test_invalid_configuration_is_reported_and_not_applied(editor):
    editor.id_edit.setText("tei-minimal")
    issues = editor.check()
    assert any("already used by the built-in" in i.message for i in issues)
    assert not editor.apply() and editor.result_profile is None
    editor.id_edit.setText("has spaces")
    assert any("not valid" in i.message for i in editor.check())
    assert "problem(s)" in editor.check_status.text()
    editor.id_edit.setText("ok-id")
    editor.select_type("person")
    editor.type_label_edit.setText("")
    editor._commit()
    issues = editor.check()
    assert [(i.rule_id, i.message) for i in issues] == [("person", "display label is empty")]


def test_cancel_leaves_the_project_unchanged(lorca, editor):
    before = (lorca.project.profile, lorca.project.annotations, lorca.project.states.as_dict())
    editor.select_type("person")
    editor.type_label_edit.setText("Changed")
    editor._commit()
    editor.reject()
    assert editor.result_profile is None
    assert (lorca.project.profile, lorca.project.annotations,
            lorca.project.states.as_dict()) == before


def test_types_and_attributes_used_by_annotations_are_protected(lorca):
    annotate(lorca, NAME, "person", {"ref": "#lorca"})
    editor = lorca.profile_editor()
    editor.select_type("person")
    assert "(in use)" in editor.types.item(0).text()
    assert not editor.remove_type() and len(editor.rules) == 4
    assert "used by existing annotations" in editor.messages[-1]
    assert not editor.element_combo.isEnabled()
    assert editor.type_id_edit.isReadOnly()
    assert not editor.attribute_editable("ref") and editor.attribute_editable("when")


def test_applying_a_profile_updates_labels_and_stales_tei(lorca):
    annotate(lorca, NAME, "person", {"ref": "#lorca"})
    lorca.generate_tei()
    editor = lorca.profile_editor()
    editor.select_type("person")
    editor.type_label_edit.setText("Person mentioned")
    editor._commit()
    assert editor.apply()
    assert lorca.apply_profile(editor.result_profile)
    assert lorca.project.profile.id == "tei-minimal-custom"
    combo = lorca.annotation_panel.type_combo
    assert combo.itemText(0) == "Person mentioned <persName>"
    assert "Annotation profile: <b>Minimal TEI" in lorca.annotation_panel.profile_label.text()
    assert lorca.project.state(A.TEI) is S.STALE
    assert len(lorca.project.annotations) == 1
    assert "is now active" in lorca.last_status


def test_failed_import_changes_nothing(lorca, tmp_path):
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad, "w") as zf:
        zf.writestr("profile.json", json.dumps({"id": "x", "version": "1", "schema": "schema.rng",
                                                "rules": [{"id": "v", "annotation_type": "v",
                                                           "element": "app",
                                                           "construction": "apparatus"}]}))
        zf.writestr("schema.rng", b"<grammar/>")
    before = (lorca.project.profile, lorca.project.states.as_dict())
    assert not lorca.import_profile_package(bad)
    assert "construction 'apparatus' is not supported" in lorca.messages[-1]
    assert (lorca.project.profile, lorca.project.states.as_dict()) == before


def test_builtin_profile_is_not_exported(lorca, tmp_path):
    assert not lorca.export_profile_package(tmp_path / "x.zip")
    assert "duplicate and customise it" in lorca.messages[-1]
    assert not (tmp_path / "x.zip").exists()


# --- regression: the real "Add type" button (clicked passes checked=False) ---------
def click_add(editor):
    editor.add_button.click()  # through the Qt signal, as a user does
    return editor.rules[-1]


def test_add_button_adds_and_selects_a_type_with_four_types(editor):
    assert editor.types.count() == 4
    rule = click_add(editor)
    assert editor.types.count() == 5 and len(editor.rules) == 5
    assert (rule.id, rule.label, rule.element) == ("new-type", "New type", "persName")
    assert editor.types.currentRow() == 4
    assert editor.type_label_edit.text() == "New type"
    assert "Added “New type”" in editor.check_status.text()
    second = click_add(editor)
    assert second.id == "new-type-2" and editor.types.count() == 6


def test_add_button_after_removing_a_type(editor):
    editor.select_type("organisation")
    editor.remove_button.click()
    assert editor.types.count() == 3
    click_add(editor)
    assert editor.types.count() == 4
    assert editor.types.item(3).text().startswith("New type  <persName>")


def test_add_button_on_an_empty_list(editor):
    while editor.rules:
        editor.types.setCurrentRow(0)
        editor.remove_button.click()
    assert editor.types.count() == 0 and not editor.type_box.isEnabled()
    click_add(editor)
    assert editor.types.count() == 1 and editor.type_box.isEnabled()


def test_add_button_explains_when_no_type_can_be_added(lorca, tmp_path):
    from dataclasses import replace

    from semquill.gui.profile_editor import ProfileEditor

    other = tmp_path / "other.rng"
    other.write_bytes(lorca.project.profile.schema_path.read_bytes() + b"<!-- other -->")
    e = ProfileEditor(replace(lorca.project.profile, schema_path=other), interactive=False)
    e.add_button.click()
    assert len(e.rules) == 4  # nothing added ...
    assert "could not be added" in e.messages[-1]  # ... and the reason is shown
    assert "no verified catalogue" in e.messages[-1]
    e.deleteLater()


def test_new_type_is_configured_exported_imported_and_used(lorca, editor, tmp_path):
    from semquill.gui.main_window import MainWindow

    from .conftest import DATA, select

    assert click_add(editor).id == "new-type"  # created by the button itself
    editor.type_label_edit.setText("Mentioned organisation")
    editor.type_description_edit.setText("An organisation named in the text")
    editor.type_id_edit.setText("mentioned-org")
    editor._commit()
    editor.element_combo.setCurrentIndex(editor.element_combo.findData("orgName"))
    editor.set_attribute("ref", True, required=True)
    editor.id_edit.setText("with-new-type")
    assert editor.check() == []
    assert '<orgName xml:id="example" ref="#example">' in editor.preview_view.toPlainText()
    package = tmp_path / "with-new-type.zip"
    assert editor.export_to(package)

    w = MainWindow(interactive=False)
    (tmp_path / "doc.txt").write_bytes((DATA / "lorca_birth.txt").read_bytes())
    w.new_project_from_txt(tmp_path / "doc.txt")
    assert w.import_profile_package(package), w.messages
    combo = w.annotation_panel.type_combo
    assert "Mentioned organisation <orgName>" in [combo.itemText(i) for i in range(combo.count())]
    target = select(w, 0, "Fuente Vaqueros")
    w.annotate_selection("mentioned-org", {"ref": "#fv"})
    (a,) = [a for a in w.project.annotations if a.target == target]
    w.generate_tei()
    assert f'<orgName xml:id="{a.id}" ref="#fv">Fuente Vaqueros</orgName>' in w.tei_view.toPlainText()
    w.validate_tei()
    assert w.project.tei_report.conforms and w.messages == []
    w.dirty = False
    w.close()


def test_relabelling_builtin_types_is_an_alternative_to_remove_and_add(editor):
    for type_id, label in (("person", "Correspondent"), ("place", "Location"),
                           ("date", "Letter date")):
        editor.select_type(type_id)
        editor.type_label_edit.setText(label)
        editor._commit()
    editor.select_type("person")
    editor.set_attribute("when", False)
    editor.select_type("organisation")
    editor.remove_button.click()
    editor.id_edit.setText("letters-relabelled")
    assert editor.check() == []
    profile = editor.profile()
    assert [(r.id, r.display_label, r.element, [a.name for a in r.attributes])
            for r in profile.rules] == [
        ("person", "Correspondent", "persName", ["ref"]),
        ("place", "Location", "placeName", ["ref"]),
        ("date", "Letter date", "date", ["when"])]


# --- typed references (Phase B1) -----------------------------------------------------
def typed_editor(editor):
    from semquill.profiles.capabilities import TYPED_CATALOGUE

    assert "rs" not in editor.available_elements()  # not with the minimal schema
    assert editor.select_schema(TYPED_CATALOGUE)
    assert "rs" in editor.available_elements()
    editor.add_button.click()
    editor.element_combo.setCurrentIndex(editor.element_combo.findData("rs"))
    return editor


def test_fixed_type_updates_the_preview_and_is_shown_as_fixed(editor):
    typed_editor(editor)
    editor.set_attribute("type", True, fixed="person")
    editor.set_attribute("ref", True)
    assert 'type="person" ref="#example"' in editor.preview_view.toPlainText()
    editor.set_attribute("type", True, fixed="place")
    assert 'type="place"' in editor.preview_view.toPlainText()
    from PySide6.QtCore import Qt

    from semquill.gui.profile_editor import FIXED, NAME
    rows = {editor.attributes.item(r, NAME).text(): r for r in range(editor.attributes.rowCount())}
    editable = lambda name: bool(  # noqa: E731
        editor.attributes.item(rows[name], FIXED).flags() & Qt.ItemFlag.ItemIsEditable)
    assert editable("@type") and not editable("@ref")  # only @type can be fixed


def test_conflicting_fixed_and_required_is_reported_not_swallowed(editor):
    typed_editor(editor)
    editor.set_attribute("type", True, required=True, fixed="person")
    assert any("cannot also be required" in editor.issues.item(i).text()
               for i in range(editor.issues.count()))
    assert editor.rules[-1].attribute("type") is None  # draft not silently changed


def test_invalid_fixed_value_is_rejected_by_the_check(editor):
    typed_editor(editor)
    editor.set_attribute("type", True, fixed="two words")
    editor.id_edit.setText("typed-x")
    assert any("is not a valid @type" in i.message for i in editor.check())
    assert not editor.apply()


def test_schema_change_is_blocked_while_types_need_it(editor):
    from semquill.profiles.capabilities import MINIMAL_CATALOGUE, TYPED_CATALOGUE

    typed_editor(editor)
    assert not editor.select_schema(MINIMAL_CATALOGUE)
    assert editor.catalogue is TYPED_CATALOGUE
    assert "cannot be changed" in editor.messages[-1] and "<rs>" in editor.messages[-1]


def test_annotation_panel_shows_fixed_type_read_only(lorca, editor):
    typed_editor(editor)
    editor.type_label_edit.setText("Person mention")
    editor.type_id_edit.setText("person-mention")
    editor._commit()
    editor.set_attribute("type", True, fixed="person")
    editor.set_attribute("ref", True)
    editor.id_edit.setText("typed-x")
    assert editor.apply() and lorca.apply_profile(editor.result_profile)
    panel = lorca.annotation_panel
    panel.type_combo.setCurrentIndex(panel.type_combo.findData("person-mention"))
    assert panel.type_combo.currentText() == "Person mention <rs>"
    assert "@type = person" in panel.form.fixed_label("type").text()
    assert "fixed by the annotation profile" in panel.form.fixed_label("type").toolTip().lower()
    assert set(panel.form._inputs) == {"ref"}
