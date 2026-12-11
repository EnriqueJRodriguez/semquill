"""The demonstration path (encoding -> alternative mappings -> repair) driven through the GUI.

Steps follow the validation-guided workflow: every action reveals its
result, the SHACL violation is explained and inspectable, mapping-aware
guidance points at the responsible annotation field, and the researcher
repairs it and observes conformance. Nothing here is specific to the Lorca
data beyond the inputs: the same mechanisms serve any project and mapping.

Set SEMQUILL_DEMO_SCREENSHOTS=<dir> to save a screenshot after key steps.
"""

import os
from pathlib import Path

from semquill.domain.artifacts import Artifact as A
from semquill.domain.artifacts import ArtifactState as S
from semquill.gui.main_window import MainWindow

from .conftest import DATA, select

NAME = "Federico García Lorca"


def shot(w, name):
    directory = os.environ.get("SEMQUILL_DEMO_SCREENSHOTS")
    if directory:
        w.show()
        from PySide6.QtWidgets import QApplication

        QApplication.processEvents()
        w.grab().save(str(Path(directory) / f"{name}.png"))


def shacl_rows(w):
    return [i for i, r in enumerate(w.validation_panel.results) if r.layer.value == "shacl"]


def test_demo_workflow(qapp, tmp_path):
    original = tmp_path / "lorca.txt"
    original.write_bytes((DATA / "lorca_birth.txt").read_bytes())
    raw = original.read_bytes()

    # 1. import the Lorca source
    w = MainWindow(interactive=False)
    w.new_project_from_txt(original)

    # the active TEI profile and its annotation types are explained
    panel_a = w.annotation_panel
    assert "Annotation profile: <b>Minimal TEI" in panel_a.profile_label.text()
    assert [panel_a.type_combo.itemText(i) for i in range(panel_a.type_combo.count())] == [
        "Personal name <persName>", "Place name <placeName>",
        "Organisation name <orgName>", "Date <date>"]

    # 2. annotate Person / Place / Date through source selections
    for text, type_, props in ((NAME, "person", {"ref": "#lorca"}),
                               ("Fuente Vaqueros", "place", {}),
                               ("1898", "date", {"when": "1898"})):
        select(w, 0, text)
        w.annotation_panel.type_combo.setCurrentIndex(w.annotation_panel.type_combo.findData(type_))
        w.annotation_panel.table.clearSelection()
        for key, value in props.items():
            w.annotation_panel.form.input(key).setText(value)
        w.annotation_panel.annotate_button.click()
    assert len(w.project.annotations) == 3
    person = next(a for a in w.project.annotations if a.type == "person")
    panel_a.select(person.id)
    assert "person's name occurring in the source text" in panel_a.type_description.text()
    assert "TEI: @ref" in panel_a.form.label("ref").text()
    assert "date associated" in panel_a.form.input("when").toolTip()
    shot(w, "00-annotation-profile")

    # 3-4. generate TEI -> the TEI tab is shown
    w.gen_tei_action.trigger()
    assert w.tabs.currentWidget() is w.tei_view
    assert f'<persName xml:id="{person.id}" ref="#lorca">{NAME}</persName>' in w.tei_view.toPlainText()
    tei_text = w.tei_view.toPlainText()
    shot(w, "01-tei")

    # 5-6. validate TEI -> the Validation tab shows conformance
    w.val_tei_action.trigger()
    assert w.tabs.currentWidget() is w.validation_panel
    assert "TEI validation passed" in w.validation_panel.summary_title.text()
    assert "TEI (Relax NG): CONFORMS" in w.validation_panel.tei_label.text()

    # Alternative mappings: mapping A, then mapping B edited in the editor; TEI untouched
    w.load_mapping_file(DATA / "mapping_a.json")
    # the mapping editor is in Configuration; loading shows the RDF route of Export
    assert w.workspace_tabs.currentWidget() is w.export_page and w.export_panel.route() == 1
    w.gen_rdf_action.trigger()
    assert "schema:Person" in w.rdf_view.toPlainText()
    w.mapping_editor._add_ns_row("crm", "http://www.cidoc-crm.org/cidoc-crm/")
    w.mapping_editor.types_edit.setText("crm:E21_Person")
    w.mapping_editor.apply_button.click()
    w.gen_rdf_action.trigger()
    assert "crm:E21_Person" in w.rdf_view.toPlainText()
    assert w.tei_view.toPlainText() == tei_text
    shot(w, "02-rdf-mapping-b")

    # 7-9. load the birth-date mapping, generate RDF -> the RDF tab is shown
    w.load_mapping_file(DATA / "birth_date_mapping.json")
    # the mapping editor is in Configuration; loading shows the RDF route of Export
    assert w.workspace_tabs.currentWidget() is w.export_page and w.export_panel.route() == 1
    w.gen_rdf_action.trigger()
    assert w.tabs.currentWidget() is w.rdf_view
    assert "schema:Person" in w.rdf_view.toPlainText()

    # 10-13. load shapes, validate -> Validation tab with one SHACL violation
    w.load_shapes_file(DATA / "birth_date_shapes.ttl")
    assert "Ready to validate." in w.last_status
    w.val_shacl_action.trigger()
    panel = w.validation_panel
    assert w.tabs.currentWidget() is panel
    assert "SHACL validation: 1 violation" in panel.summary_title.text()
    assert "DOES NOT CONFORM · 1 violation · report CURRENT" in panel.shacl_label.text()
    (row,) = shacl_rows(w)
    assert str(panel.results[row].result_path) == "https://schema.org/birthDate"

    # 14-15. the inspector explains the missing birth date; the constraint is
    # available under the expandable technical details
    details = panel.inspector.toPlainText()
    assert "Missing required property" in details
    assert f"“{NAME}”" in details and "does not have a schema:birthDate value" in details
    assert "https://schema.org/birthDate" in details  # affected property
    assert panel.technical.isHidden()
    panel.show_technical(True)
    technical = panel.technical.toPlainText()
    assert "sh:minCount 1" in technical and "ex:PersonBirthDateShape" in technical
    assert "http://www.w3.org/ns/shacl#MinCountConstraintComponent" in technical
    shot(w, "03a-technical-details")
    panel.show_technical(False)

    # 16-18. select the violation -> source passage and person annotation
    w.annotation_panel.table.clearSelection()
    w.source_view.focus_target(None)
    panel.select_result(row)
    assert w.source_view.focused_target == person.target
    assert w.source_view.selected_text(w.source_view.focused_target) == NAME
    assert w.annotation_panel.selected_id() == person.id
    origin = panel.origins.topLevelItem(0)
    assert [origin.text(c) for c in range(4)] == [NAME, "Personal name", "persName", "person"]
    assert panel.origin_details(0)["Annotation ID"] == person.id

    # 19-20. mapping-aware guidance identifies @when and highlights the field
    form = w.annotation_panel.form
    assert form.highlighted == "when"
    assert "schema:birthDate" in form.marker("when").text()
    assert "generates schema:birthDate" in form.usage_label("when").text()  # mapping usage
    assert "Associated date (TEI @when)" in panel.repair_list.item(0).text()
    assert form.input("when").text() == ""  # nothing filled in automatically
    shot(w, "03-violation-guided")

    # 21-23. the researcher enters 1898 and applies -> downstream becomes stale
    form.input("when").setText("1898")
    w.annotation_panel.apply_button.click()
    for artifact in (A.TEI, A.RDF, A.SHACL_VALIDATION):
        assert w.project.state(artifact) is S.STALE
    assert shacl_rows(w) == []  # the stale violation is no longer listed
    assert "NOT RUN on the current inputs" in panel.shacl_label.text()

    # 24-26. regenerate, revalidate -> CONFORMS
    w.gen_tei_action.trigger()
    w.val_tei_action.trigger()
    w.gen_rdf_action.trigger()
    w.val_shacl_action.trigger()
    assert "SHACL validation passed" in panel.summary_title.text()
    assert "CONFORMS · report CURRENT" in panel.shacl_label.text()
    assert '"1898"^^xsd:gYear' in w.rdf_view.toPlainText()
    verified = panel.verified_label.text()
    assert not panel.verified_label.isHidden()
    assert "@when = 1898" in verified and "schema:birthDate" in verified
    shot(w, "04-conforms")

    # 27. save, reopen in a fresh window and regenerate everything
    assert w.save_project_to(tmp_path / "project")
    w.dirty = False
    w.close()
    w2 = MainWindow(interactive=False)
    w2.open_project_dir(tmp_path / "project")
    assert w2.project.state(A.SHACL_VALIDATION) is S.MISSING
    assert "has not been generated" in w2.rdf_view.toPlainText()
    for action in (w2.gen_tei_action, w2.val_tei_action, w2.gen_rdf_action, w2.val_shacl_action):
        assert action.isEnabled(), action.text()
        action.trigger()
    assert "CONFORMS · report CURRENT" in w2.validation_panel.shacl_label.text()
    assert w2.validation_panel.verified_label.isHidden()  # not restored from disk
    assert w.messages == [] and w2.messages == []
    assert original.read_bytes() == raw
    w2.dirty = False
    w2.close()
