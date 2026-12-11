"""Export by result (TEI XML / RDF), the mapping editor in Configuration,
integrity diagnostics and the legacy profile out of the ordinary flow (offscreen
widget tests; not a manual session)."""

from pathlib import Path

import pytest

from semquill.gui.export_view import (
    ERROR,
    NOT_RUN,
    OK,
    RDF_ROUTE,
    STALE,
    TEI_ROUTE,
)

from .conftest import select

ROOT = Path(__file__).parents[2]
MCKG = ROOT / "evaluation" / "reference-materials"
PROFILE = ROOT / "configurations" / "mckg" / "mckg-profile.zip"
MAPPING = ROOT / "evaluation" / "d93" / "initial-project" / "mappings" / "mapping.json"
SHAPES = ROOT / "configurations" / "mckg" / "shapes" / "mckg-source.strict.shacl.ttl"


@pytest.fixture
def d93(window, tmp_path):
    path = tmp_path / "D93.txt"
    path.write_bytes((MCKG / "D93.txt").read_bytes())
    assert window.new_semantic_project(path, PROFILE), window.messages
    select(window, 0, "Alffonso Ferrándiz")
    window.open_entity_form()
    form = window.context.entity_form
    form.type_combo.setCurrentIndex(form.type_combo.findData("person"))
    form.create_button.click()
    return window


def menu_titles(window, menu):
    found = next(a.menu() for a in window.menuBar().actions() if a.text() == menu)
    return [a.text() for a in found.actions()]


def test_export_is_organised_by_result_and_the_mapping_editor_is_elsewhere(d93):
    w = d93
    x = w.export_panel
    assert [x.format_bar.tabText(i) for i in range(2)] == ["TEI XML", "RDF / Turtle"]
    assert x.tei_button.text() == "Generate and validate TEI"
    assert x.rdf_button.text() == "Generate and validate RDF"
    assert w.tabs.indexOf(w.mapping_editor) == -1  # not in Export
    assert w.config_tabs.indexOf(w.mapping_editor) >= 0
    w.config_mapping_action.trigger()
    assert w.workspace_tabs.currentWidget() is w.config_page
    assert "Annotations: 1" in x.header.text() and "Integrity: consistent" in x.header.text()
    assert w.technical.isHidden()  # technical states only on request


def test_tei_route_one_action_separate_results_and_stale_state(d93, tmp_path):
    w = d93
    x = w.export_panel
    rows = x.tei_rows
    assert rows["generation"].level == NOT_RUN and not x.save_tei_button.isEnabled()
    x.show_route(TEI_ROUTE)
    x.tei_button.click()
    assert w.messages == []
    assert [rows[k].level for k in ("generation", "validity", "conservation",
                                    "representable")] == [OK, OK, OK, OK]
    assert "every annotation is in the TEI" in rows["conservation"].state.text()
    assert x.save_tei_button.isEnabled()
    w.export_tei_to(tmp_path / "d93.xml")
    assert (tmp_path / "d93.xml").read_bytes().startswith(b"<?xml")
    rows["conservation"].details.click()
    assert "Every association of the project is in the TEI" in w.last_details
    # a change makes the results out of date, shown as such (not hidden, not current)
    select(w, 0, "Fueio")
    w.open_entity_form()
    w.context.entity_form.type_combo.setCurrentIndex(
        w.context.entity_form.type_combo.findData("place"))
    w.context.entity_form.create_button.click()
    assert rows["generation"].level == STALE and "out of date" in rows["generation"].state.text()
    assert rows["validity"].level == STALE and rows["conservation"].level == STALE


def test_rdf_route_without_shapes_then_with_shapes(d93, tmp_path):
    w = d93
    x = w.export_panel
    x.show_route(RDF_ROUTE)
    assert not x.rdf_button.isEnabled() and "none selected" in x.mapping_label.text()
    w.load_mapping_file(MAPPING)
    assert x.rdf_button.isEnabled() and "d93" in x.mapping_label.text().lower()
    x.rdf_button.click()  # TEI is generated first, then RDF, coverage
    assert w.messages == [], w.messages
    r = x.rdf_rows
    assert r["generation"].level == OK and "triple(s)" in r["generation"].state.text()
    assert r["coverage"].level in (OK, "warning")
    assert r["shacl"].level == NOT_RUN
    assert "SHACL validation not run: no shapes configured." in r["shacl"].state.text()
    assert "SHACL validation not run: no shapes configured." in w.last_status
    assert w.tabs.currentWidget() is w.triple_view and w.triple_view.table.rowCount() > 0
    assert x.save_rdf_button.isEnabled()
    w.export_turtle_to(tmp_path / "d93.ttl")
    assert (tmp_path / "d93.ttl").stat().st_size > 0
    w.load_shapes_file(SHAPES)
    x.rdf_button.click()
    assert r["shacl"].level in (OK, ERROR) and "not run" not in r["shacl"].state.text()
    r["coverage"].details.click()
    assert "transformed" in w.last_details


def test_example_d93_project_exports_with_one_action_per_format(window, tmp_path):
    """E3/E4: the ready D93 project of examples/d93, exported without opening the
    mapping editor (its mapping and shapes come with the project)."""
    import shutil
    shutil.copytree(ROOT / "examples" / "d93" / "project", tmp_path / "d93")
    assert window.open_project_dir(tmp_path / "d93"), window.messages
    x = window.export_panel
    x.show_route(TEI_ROUTE)
    x.tei_button.click()
    assert [x.tei_rows[k].level for k in ("generation", "validity", "conservation")] == [
        OK, OK, OK]
    window.export_tei_to(tmp_path / "d93.xml")
    x.show_route(RDF_ROUTE)
    assert "mckg-charters" in x.mapping_label.text()  # the shared MCKG mapping
    x.rdf_button.click()
    assert window.messages == [], window.messages
    assert x.rdf_rows["generation"].level == OK and "108 triple(s)" in \
        x.rdf_rows["generation"].state.text()
    assert x.rdf_rows["shacl"].level == OK and "conforms" in x.rdf_rows["shacl"].state.text()
    window.export_turtle_to(tmp_path / "d93.ttl")
    assert window.workspace_tabs.currentWidget() is not window.config_page
