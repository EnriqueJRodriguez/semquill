"""MainWindow: GUI actions route through Project; states drive views and actions."""

import pytest
from rdflib import Graph

from semquill.domain.annotation import Target
from semquill.domain.artifacts import Artifact as A
from semquill.domain.artifacts import ArtifactState as S
from semquill.gui.validation_panel import NO_SOURCE

from .conftest import DATA, select

NAME = "Federico García Lorca"


def annotate(w, text, type_, props=None, block=0, occurrence=0):
    target = select(w, block, text, occurrence)
    w.annotate_selection(type_, props or {})
    return next(a for a in w.project.annotations if a.target == target)


def test_window_initializes_without_project(window):
    assert window.project is None
    assert window.new_action.isEnabled() and window.open_action.isEnabled()
    for action in (window.save_action, window.gen_tei_action, window.val_tei_action,
                   window.gen_rdf_action, window.val_shacl_action, window.export_tei_action):
        assert not action.isEnabled()
    assert window.messages == []


def test_import_displays_source_immutably(lorca):
    source = lorca.project.source
    assert lorca.source_view.toPlainText() == source.blocks[0].text
    assert lorca.source_view.isReadOnly()
    assert lorca.project.state(A.TEI) is S.MISSING


def test_selection_creates_annotation_with_domain_offsets(lorca):
    ann = annotate(lorca, NAME, "person", {"ref": "#lorca"})
    assert ann.target == Target("b1", 0, 21)
    assert ann.annotated_text(lorca.project.source) == NAME
    assert ann.id.startswith("ann-")
    assert lorca.annotation_panel.selected_id() == ann.id
    assert len(lorca.source_view.extraSelections()) == 2  # highlight + focus
    assert lorca.source_view.toPlainText() == lorca.project.source.blocks[0].text


def test_edit_and_delete_go_through_core(lorca):
    ann = annotate(lorca, NAME, "person", {"ref": "#lorca"})
    lorca.generate_tei()
    assert lorca.project.state(A.TEI) is S.CURRENT
    lorca.annotation_panel.form.input("when").setText("1898")
    lorca.annotation_panel.apply_button.click()
    assert dict(lorca.project.annotation(ann.id).properties) == {"ref": "#lorca", "when": "1898"}
    assert lorca.project.state(A.TEI) is S.STALE
    assert "STALE" in lorca.tei_view.toPlainText()  # stale TEI is not displayed
    lorca.annotation_panel.delete_button.click()
    assert lorca.project.annotations == ()
    assert lorca.annotation_panel.table.rowCount() == 0


def test_domain_errors_are_shown_not_raised(lorca):
    lorca.annotate_selection("person", {})  # nothing selected
    assert "select some source text" in lorca.messages[-1]
    annotate(lorca, NAME, "person")
    select(lorca, 0, "Lorca nació")  # crosses the person span: kept (stand-off)
    lorca.annotate_selection("place", {})
    assert len(lorca.project.annotations) == 2 and len(lorca.project.crossing()) == 1
    lorca.generate_rdf()  # no mapping yet
    assert lorca.messages[-1].startswith("Generate RDF:")
    lorca.load_shapes_file(DATA / "lorca_birth.txt")  # not Turtle
    assert "Load shapes" in lorca.messages[-1]


def test_actions_follow_artifact_states(lorca):
    annotate(lorca, NAME, "person", {"ref": "#lorca"})
    assert lorca.gen_tei_action.isEnabled() and not lorca.val_tei_action.isEnabled()
    lorca.generate_tei()
    assert lorca.val_tei_action.isEnabled() and lorca.export_tei_action.isEnabled()
    assert not lorca.gen_rdf_action.isEnabled()  # no mapping
    lorca.load_mapping_file(DATA / "birth_date_mapping.json")
    assert lorca.gen_rdf_action.isEnabled()
    lorca.generate_rdf()
    assert lorca.export_ttl_action.isEnabled()
    assert not lorca.val_shacl_action.isEnabled()  # no shapes
    lorca.load_shapes_file(DATA / "birth_date_shapes.ttl")
    assert lorca.val_shacl_action.isEnabled()
    annotate(lorca, "Fuente Vaqueros", "place")
    assert not lorca.gen_rdf_action.isEnabled()  # TEI stale
    assert not lorca.val_shacl_action.isEnabled()
    assert "STALE" in lorca.state_label.text()


def run_repair_pipeline(w):
    w.generate_tei()
    w.validate_tei()
    w.generate_rdf()
    w.validate_shacl()


@pytest.fixture
def violated(lorca):
    person = annotate(lorca, NAME, "person", {"ref": "#lorca"})
    lorca.load_mapping_file(DATA / "birth_date_mapping.json")
    lorca.load_shapes_file(DATA / "birth_date_shapes.ttl")
    run_repair_pipeline(lorca)
    assert lorca.messages == []
    return lorca, person


def test_single_trace_navigates_to_source_and_annotation(violated):
    w, person = violated
    w.annotation_panel.table.clearSelection()
    w.source_view.focus_target(None)
    shacl_rows = [i for i, r in enumerate(w.validation_panel.results) if r.layer.value == "shacl"]
    (row,) = shacl_rows
    w.validation_panel.select_result(row)
    assert w.source_view.focused_target == person.target
    assert w.source_view.selected_text(person.target) == NAME
    assert w.annotation_panel.selected_id() == person.id  # ready to repair
    assert w.validation_panel.origins.topLevelItem(0).text(0) == NAME


def test_stale_shacl_result_not_presented(violated):
    w, person = violated
    assert any(r.layer.value == "shacl" for r in w.validation_panel.results)
    w.modify_annotation(person.id, {"ref": "#lorca", "when": "1898"})
    assert w.project.state(A.SHACL_VALIDATION) is S.STALE
    assert not any(r.layer.value == "shacl" for r in w.validation_panel.results)
    assert "STALE" in w.validation_panel.shacl_label.text()
    assert "STALE" in w.rdf_view.toPlainText()


def test_multiple_candidates_selectable(window, tmp_path):
    path = tmp_path / "lorca.txt"
    path.write_bytes((DATA / "lorca_letter.txt").read_bytes())
    window.new_project_from_txt(path)
    first = annotate(window, NAME, "person", {"ref": "#lorca"}, block=0)
    second = annotate(window, NAME, "person", {"ref": "#lorca"}, block=1)
    window.load_mapping_file(DATA / "birth_date_mapping.json")
    window.load_shapes_file(DATA / "birth_date_shapes.ttl")
    run_repair_pipeline(window)
    (row,) = [i for i, r in enumerate(window.validation_panel.results) if r.layer.value == "shacl"]
    window.source_view.focus_target(None)
    window.validation_panel.select_result(row)
    assert window.source_view.focused_target is None  # no arbitrary pick
    assert len(window.validation_panel.candidate_traces()) == 2
    window.validation_panel.choose_candidate(1)
    chosen = window.validation_panel.candidate_traces()[1]
    assert window.source_view.focused_target == chosen.source_target
    assert {t.id for t in window.validation_panel.candidate_traces()} == {first.id, second.id}


def test_zero_candidates_do_not_crash(violated, tmp_path):
    w, _ = violated
    shapes = tmp_path / "nobody.ttl"
    shapes.write_text("""@prefix sh: <http://www.w3.org/ns/shacl#> . @prefix schema: <https://schema.org/> .
<https://example.org/S> a sh:NodeShape ; sh:targetNode <https://example.org/id/nobody> ;
  sh:property [ sh:path schema:name ; sh:minCount 1 ] .""", encoding="utf-8")
    w.load_shapes_file(shapes)
    w.validate_shacl()
    (row,) = [i for i, r in enumerate(w.validation_panel.results) if r.layer.value == "shacl"]
    w.source_view.focus_target(None)
    w.validation_panel.select_result(row)
    assert w.source_view.focused_target is None
    assert w.validation_panel.origins.topLevelItem(0).text(0) == NO_SOURCE
    assert w.messages == []


def test_tei_validation_navigates_to_source(lorca):
    date = annotate(lorca, "1898", "date", {"when": "the year 1898"})
    lorca.generate_tei()
    lorca.validate_tei()
    (row,) = [i for i, r in enumerate(lorca.validation_panel.results) if r.layer.value == "tei"]
    lorca.annotation_panel.table.clearSelection()
    lorca.source_view.focus_target(None)
    lorca.validation_panel.select_result(row)
    assert lorca.source_view.focused_target == date.target
    assert lorca.annotation_panel.selected_id() == date.id


def test_mapping_editor_changes_rdf_not_tei(lorca):
    annotate(lorca, NAME, "person", {"ref": "#lorca"})
    lorca.generate_tei()
    tei_before = lorca.tei_view.toPlainText()
    lorca.load_mapping_file(DATA / "mapping_a.json")
    lorca.generate_rdf()
    assert "schema:Person" in lorca.rdf_view.toPlainText()
    editor = lorca.mapping_editor
    editor._add_ns_row("crm", "http://www.cidoc-crm.org/cidoc-crm/")
    editor.types_edit.setText("crm:E21_Person")
    editor.apply_button.click()
    assert lorca.project.state(A.RDF) is S.STALE and lorca.project.state(A.TEI) is S.CURRENT
    lorca.generate_rdf()
    assert "crm:E21_Person" in lorca.rdf_view.toPlainText()
    assert "schema:Person" not in lorca.rdf_view.toPlainText()
    assert lorca.tei_view.toPlainText() == tei_before


def test_exports(violated, tmp_path):
    w, _ = violated
    w.export_tei_to(tmp_path / "out.xml")
    w.export_turtle_to(tmp_path / "out.ttl")
    assert (tmp_path / "out.xml").read_text(encoding="utf-8").startswith("<?xml")
    assert len(Graph().parse(tmp_path / "out.ttl", format="turtle")) == len(w.project.rdf)
    w.save_mapping_file(tmp_path / "m.json")
    assert (tmp_path / "m.json").exists()


def test_save_open_and_checksum_failure(violated, tmp_path):
    w, person = violated
    assert w.dirty
    assert w.save_project_to(tmp_path / "proj")
    assert not w.dirty and w.project_dir == tmp_path / "proj"
    w.open_project_dir(tmp_path / "proj")
    assert [a.id for a in w.project.annotations] == [person.id]
    assert w.project.state(A.SHACL_VALIDATION) is S.MISSING
    assert w.mapping_editor.to_mapping() == w.project.mapping
    stored = tmp_path / "proj" / "source" / "lorca.txt"
    stored.write_bytes(stored.read_bytes() + b"tampered")
    w.open_project_dir(tmp_path / "proj")
    assert "checksum" in w.messages[-1]
    assert [a.id for a in w.project.annotations] == [person.id]  # previous project kept
