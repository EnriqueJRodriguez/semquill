"""MainWindow: action feedback, verdict display and mapping-aware repair guidance."""

from semquill.domain.artifacts import Artifact as A
from semquill.domain.artifacts import ArtifactState as S
from semquill.mapping.serialization import (
    load_mapping,
    mapping_from_dict,
    mapping_to_dict,
    save_mapping,
)

from .conftest import DATA
from .test_main_window import NAME, annotate


def test_actions_reveal_their_results_without_dialogs(lorca):
    w = lorca
    annotate(w, NAME, "person", {"ref": "#lorca"})
    w.generate_tei()
    assert w.tabs.currentWidget() is w.tei_view
    assert w.last_status == "TEI generated successfully."
    w.validate_tei()
    assert w.tabs.currentWidget() is w.validation_panel
    assert w.last_status == "TEI validation completed: conforms."
    assert "TEI validation passed" in w.validation_panel.summary_title.text()

    w.load_mapping_file(DATA / "birth_date_mapping.json")
    # the mapping editor is in Configuration; loading shows the RDF route of Export
    assert w.workspace_tabs.currentWidget() is w.export_page and w.export_panel.route() == 1
    assert "lorca-persons" in w.last_status and "2 rules" in w.last_status
    w.load_shapes_file(DATA / "birth_date_shapes.ttl")
    assert "birth_date_shapes.ttl" in w.last_status and "Generate RDF, then validate." in w.last_status
    assert "birth_date_shapes.ttl" in w.shapes_label.text()
    assert w.shapes_label.toolTip() == "Generate RDF, then validate."

    w.generate_rdf()
    assert w.tabs.currentWidget() is w.rdf_view
    assert w.last_status.startswith("RDF generated successfully")
    assert w.shapes_label.toolTip() == "Ready to validate."

    w.validate_shacl()
    assert w.tabs.currentWidget() is w.validation_panel
    assert w.last_status == "SHACL validation completed: 1 violation."
    assert "SHACL validation: 1 violation" in w.validation_panel.summary_title.text()
    # the violation is opened in the inspector immediately
    assert w.validation_panel.current is w.project.shacl_report.results[0]
    assert "Missing required property" in w.validation_panel.inspector.toPlainText()
    assert w.messages == []  # no dialog was needed


def test_status_bar_separates_freshness_from_verdict(lorca):
    w = lorca
    person = annotate(w, NAME, "person", {"ref": "#lorca"})
    w.load_mapping_file(DATA / "birth_date_mapping.json")
    w.load_shapes_file(DATA / "birth_date_shapes.ttl")
    for step in (w.generate_tei, w.validate_tei, w.generate_rdf, w.validate_shacl):
        step()
    text = w.state_label.text()
    assert "TEI-val <b style='color:#2b8a3e'>CURRENT · CONFORMS</b>" in text
    assert "SHACL <b style='color:#c92a2a'>CURRENT · 1 VIOLATION</b>" in text
    w.modify_annotation(person.id, {"ref": "#lorca", "when": "1898"})
    assert "SHACL <b style='color:#868e96'>STALE · NOT RUN</b>" in w.state_label.text()
    assert "Now stale" in w.last_status and "SHACL validation" in w.last_status
    for step in (w.generate_tei, w.generate_rdf, w.validate_shacl):
        step()
    assert "SHACL <b style='color:#2b8a3e'>CURRENT · CONFORMS</b>" in w.state_label.text()
    assert w.last_status == "SHACL validation completed: conforms."


def test_preconditions_are_explained_not_reported_as_verdicts(lorca):
    w = lorca
    person = annotate(w, NAME, "person", {"ref": "#lorca"})
    w.generate_tei()
    w.generate_rdf()
    assert w.messages[-1] == ("Generate RDF: RDF generation could not run because no semantic "
                              "mapping is loaded. Load or define a mapping first.")
    w.load_mapping_file(DATA / "birth_date_mapping.json")
    w.generate_rdf()
    w.validate_shacl()
    assert "no SHACL shapes are loaded. Load shapes first." in w.messages[-1]
    w.load_shapes_file(DATA / "birth_date_shapes.ttl")
    w.modify_annotation(person.id, {"ref": "#lorca", "when": "1898"})
    w.validate_shacl()
    assert w.messages[-1] == ("Validate SHACL: SHACL validation could not run because the RDF "
                              "graph is stale. Regenerate RDF first.")
    assert w.project.state(A.SHACL_VALIDATION) is not S.ERROR  # not a verdict, not an error
    w.validate_tei()
    assert "the TEI document is stale. Generate TEI first." in w.messages[-1]
    assert not any("Error(" in m or "Traceback" in m for m in w.messages)


def test_violation_selects_annotation_and_highlights_mapped_field(lorca):
    w = lorca
    person = annotate(w, NAME, "person", {"ref": "#lorca"})
    w.load_mapping_file(DATA / "birth_date_mapping.json")
    w.load_shapes_file(DATA / "birth_date_shapes.ttl")
    for step in (w.generate_tei, w.generate_rdf, w.validate_shacl):
        step()
    w.annotation_panel.table.clearSelection()
    w.source_view.focus_target(None)
    w.validation_panel.select_result(0)

    assert w.source_view.focused_target == person.target
    assert w.annotation_panel.selected_id() == person.id
    form = w.annotation_panel.form
    assert form.highlighted == "when"
    marker = form.marker("when").text()
    assert marker.startswith("⚠ Repair candidate") and "schema:birthDate" in marker
    assert form.input("when").text() == ""  # guidance only: no value inserted
    assert w.project.annotation(person.id).properties == {"ref": "#lorca"}
    assert "Associated date (TEI @when)" in w.validation_panel.repair_list.item(0).text()

    # the researcher repairs; the old violation and highlight disappear
    form.input("when").setText("1898")
    w.annotation_panel.apply_button.click()
    assert w.validation_panel.results == [] or all(
        r.layer.value != "shacl" for r in w.validation_panel.results)
    assert form.highlighted is None


def test_changed_mapping_changes_the_highlighted_field(lorca, tmp_path):
    w = lorca
    annotate(w, NAME, "person", {"when": "1898"})
    mapping = load_mapping(DATA / "birth_date_mapping.json")
    data = mapping_to_dict(mapping)
    person = data["rules"][0]
    person["subject"] = {"source": "xml_id"}
    person["properties"][1] = {"predicate": "schema:birthDate", "source": "attribute",
                               "attribute": "ref"}
    path = tmp_path / "ref-mapping.json"
    save_mapping(mapping_from_dict(data), path)
    w.load_mapping_file(path)
    w.load_shapes_file(DATA / "birth_date_shapes.ttl")
    for step in (w.generate_tei, w.generate_rdf, w.validate_shacl):
        step()
    assert w.annotation_panel.form.highlighted == "ref"


def test_multiple_repair_candidates_are_offered(window, tmp_path):
    path = tmp_path / "lorca.txt"
    path.write_bytes((DATA / "lorca_letter.txt").read_bytes())
    window.new_project_from_txt(path)
    first = annotate(window, NAME, "person", {"ref": "#lorca"}, block=0)
    second = annotate(window, NAME, "person", {"ref": "#lorca"}, block=1)
    window.load_mapping_file(DATA / "birth_date_mapping.json")
    window.load_shapes_file(DATA / "birth_date_shapes.ttl")
    for step in (window.generate_tei, window.generate_rdf, window.validate_shacl):
        step()
    panel = window.validation_panel
    assert window.annotation_panel.form.highlighted is None  # nothing chosen silently
    assert {c.annotation_id for c in panel.repair_candidates()} == {first.id, second.id}
    panel.choose_repair(1)
    chosen = panel.repair_candidates()[1]
    assert window.annotation_panel.selected_id() == chosen.annotation_id
    assert window.annotation_panel.form.highlighted == "when"


def test_no_candidate_highlights_nothing(lorca, tmp_path):
    w = lorca
    annotate(w, NAME, "person", {"ref": "#lorca", "when": "1898"})
    shapes = tmp_path / "death.ttl"
    shapes.write_text("""@prefix sh: <http://www.w3.org/ns/shacl#> . @prefix schema: <https://schema.org/> .
<https://example.org/S> a sh:NodeShape ; sh:targetClass schema:Person ;
  sh:property [ sh:path schema:deathDate ; sh:minCount 1 ] .""", encoding="utf-8")
    w.load_mapping_file(DATA / "birth_date_mapping.json")
    w.load_shapes_file(shapes)
    for step in (w.generate_tei, w.generate_rdf, w.validate_shacl):
        step()
    panel = w.validation_panel
    assert w.annotation_panel.form.highlighted is None
    assert "No specific editable field could be identified" in panel.repair_label.text()
    assert "(blank node)" in panel.technical.toPlainText()  # blank-node shape shown
    assert "sh:minCount 1" in panel.technical.toPlainText()


def test_delete_asks_for_confirmation(lorca):
    w = lorca
    person = annotate(w, NAME, "person", {"ref": "#lorca"})
    asked = []
    w.confirm = lambda title, question: asked.append(question) or False
    w.delete_annotation(person.id)
    assert person.id in {a.id for a in w.project.annotations}  # cancelled
    assert NAME in asked[0]
    w.confirm = lambda title, question: True
    w.delete_annotation(person.id)
    assert w.project.annotations == ()


def test_unsaved_changes_are_confirmed_before_new_or_open(lorca, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    w = lorca
    assert w.dirty
    opened = []
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: opened.append(a) or ("", ""))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: opened.append(a) or "")
    # File → New project… opens the new-project dialog (document + profile)
    from semquill.gui import main_window
    monkeypatch.setattr(main_window.NewProjectDialog, "exec",
                        lambda self: opened.append("new project dialog") or 0)
    w.confirm = lambda title, question: False
    w._new_dialog()
    w._open_dialog()
    assert opened == []  # the user kept the current project
    w.confirm = lambda title, question: True
    w._new_dialog()
    w._open_dialog()
    assert len(opened) == 2


def test_annotate_selection_has_a_keyboard_shortcut(lorca):
    assert lorca.annotation_panel.annotate_button.shortcut().toString() == "Ctrl+Shift+A"


def guided_violation(w):
    person = annotate(w, NAME, "person", {"ref": "#lorca"})
    w.load_mapping_file(DATA / "birth_date_mapping.json")
    w.load_shapes_file(DATA / "birth_date_shapes.ttl")
    for step in (w.generate_tei, w.generate_rdf, w.validate_shacl):
        step()
    assert w.annotation_panel.form.highlighted == "when"  # guided to the field
    return person


def regenerate_and_validate(w):
    for step in (w.generate_tei, w.generate_rdf, w.validate_shacl):
        step()


def test_documentary_origin_is_structured(lorca):
    person = guided_violation(lorca)
    panel = lorca.validation_panel
    item = panel.origins.topLevelItem(0)
    assert [item.text(c) for c in range(4)] == [NAME, "Personal name", "persName", "person"]
    details = panel.origin_details(0)
    assert details["Annotation ID"] == person.id
    assert details["Source location"] == "block b1, characters 0–21"
    assert details["Trace mechanism"].startswith("resource provenance")


def test_verified_repair_is_shown_only_with_evidence(lorca):
    w = lorca
    person = guided_violation(w)
    w.modify_annotation(person.id, {"ref": "#lorca", "when": "1898"})
    assert w.validation_panel.verified_label.isHidden()  # stale: nothing verified yet
    regenerate_and_validate(w)
    label = w.validation_panel.verified_label
    assert not label.isHidden()
    assert "@when = 1898" in label.text() and "schema:birthDate" in label.text()
    assert "XMLSchema#gYear" in label.text()
    w.refresh()
    assert not label.isHidden()  # still the same current report
    w.validate_shacl()
    assert not label.isHidden()  # re-checked on the new report
    w.generate_rdf()  # SHACL becomes stale: the summary goes with it
    assert label.isHidden()


def test_no_verified_repair_after_unrelated_success(lorca, tmp_path):
    w = lorca
    guided_violation(w)
    lenient = tmp_path / "lenient.ttl"
    lenient.write_text("@prefix sh: <http://www.w3.org/ns/shacl#> .\n"
                       "<https://example.org/S> a sh:NodeShape .", encoding="utf-8")
    w.load_shapes_file(lenient)
    w.validate_shacl()
    assert w.project.shacl_report.conforms
    assert w.validation_panel.verified_label.isHidden()


def test_edit_changing_other_fields_is_not_tracked(lorca):
    w = lorca
    person = guided_violation(w)
    w.modify_annotation(person.id, {"ref": "#federico", "when": "1898"})
    regenerate_and_validate(w)
    assert w.validation_panel.verified_label.isHidden()


def test_any_other_input_change_discards_the_tracked_edit(lorca):
    w = lorca
    person = guided_violation(w)
    w.modify_annotation(person.id, {"ref": "#lorca", "when": "1898"})
    w.load_mapping_file(DATA / "birth_date_mapping.json")  # same file, but an input change
    regenerate_and_validate(w)
    assert w.project.shacl_report.conforms
    assert w.validation_panel.verified_label.isHidden()


def test_reopened_project_restores_no_verified_repair(lorca, tmp_path):
    from semquill.gui.main_window import MainWindow

    w = lorca
    person = guided_violation(w)
    w.modify_annotation(person.id, {"ref": "#lorca", "when": "1898"})
    regenerate_and_validate(w)
    assert w.save_project_to(tmp_path / "p")
    w2 = MainWindow(interactive=False)
    w2.open_project_dir(tmp_path / "p")
    regenerate_and_validate(w2)
    assert w2.project.shacl_report.conforms
    assert w2.validation_panel.verified_label.isHidden()
    w2.dirty = False
    w2.close()
