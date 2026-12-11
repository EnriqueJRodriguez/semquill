"""Integrity diagnostics; legacy projects are no longer created from the
interface, older ones still open (offscreen widget tests; not a manual session).

The test that *Advanced → Compatibility → New
legacy project…* was the only legacy entry point. The menu entry no longer exists;
``test_no_legacy_project_creation_in_the_interface`` checks its absence instead."""

from pathlib import Path

import pytest

from semquill.domain.annotation import EntityRecord
from semquill.domain.artifacts import Artifact, ArtifactState
from semquill.gui.export_view import NewProjectDialog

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


def test_integrity_errors_are_visible_explained_and_warned_before_rdf(d93):
    w = d93
    w.project._records.add(EntityRecord("ent-x", "date", "Fecha", {}))
    w.load_mapping_file(MAPPING)
    x = w.export_panel
    assert "1 error(s)" in x.header.text() and x.integrity_button.isVisibleTo(x)
    assert not x.rdf_warning.isHidden() and "1 error(s)" in x.rdf_warning.text()
    assert "<a href='integrity'>details</a>" in w.status_line.text()
    x.integrity_button.click()
    details = w.last_details
    assert "“Fecha” (date, entity without mention)" in details
    assert "Reason:" in details and "Action:" in details
    assert "TEI validity and SHACL conformance do not check the annotation model" in details
    w.confirm = lambda title, question: False  # the researcher declines
    x.rdf_button.click()
    assert w.project.state(Artifact.RDF) is not ArtifactState.CURRENT
    w.confirm = lambda title, question: True
    x.rdf_button.click()
    assert w.project.state(Artifact.RDF) is ArtifactState.CURRENT
    assert "Annotation model: 1 error(s)" in w.last_status


def all_action_texts(menu):
    texts = []
    for action in menu.actions():
        texts.append(action.text())
        if action.menu() is not None:
            texts += all_action_texts(action.menu())
    return texts


def test_no_legacy_project_creation_in_the_interface(window, qapp):
    menus = [a.text() for a in window.menuBar().actions()]
    assert "A&dvanced" not in menus
    texts = [t for a in window.menuBar().actions() if a.menu()
             for t in all_action_texts(a.menu())]
    assert not any("legacy" in t.lower() or "compatibility" in t.lower() for t in texts)
    assert not hasattr(window, "new_legacy_action")
    assert not hasattr(window, "_new_legacy_dialog")
    dialog = NewProjectDialog()
    assert not hasattr(dialog, "legacy") and dialog.choice() == "basic"
    radios = [b.text().lower() for b in dialog.group.buttons()]
    assert len(radios) == 2 and not any("legacy" in r for r in radios)
    dialog.deleteLater()


def test_new_projects_need_a_semantic_profile(window, tmp_path):
    """A non-semantic profile package chosen in New project is refused (one flow)."""
    path = tmp_path / "letter.txt"
    path.write_text("Clara escribe desde Toledo.", encoding="utf-8")
    legacy = ROOT / "tests" / "fixtures" / "legacy-correspondence-profile" / "historical-correspondence.zip"
    assert not window.new_semantic_project(path, legacy)
    assert window.project is None and "not a semantic profile" in window.messages[-1]
    assert window.new_semantic_project(path)  # the basic semantic profile


def test_a_semantic_project_keeps_a_semantic_profile(window, tmp_path):
    path = tmp_path / "letter.txt"
    path.write_text("Clara escribe desde Toledo.", encoding="utf-8")
    assert window.new_semantic_project(path)
    before = window.project.profile
    legacy = ROOT / "tests" / "fixtures" / "legacy-correspondence-profile" / "historical-correspondence.zip"
    assert not window.import_profile_package(legacy)
    assert window.project.profile is before and "not a semantic profile" in window.messages[-1]


def test_old_legacy_projects_still_open(window, tmp_path):
    path = tmp_path / "letter.txt"
    path.write_text("Federico García Lorca nació en Fuente Vaqueros.", encoding="utf-8")
    window.new_project_from_txt(path)  # internal: how older projects were made
    assert window.save_project_to(tmp_path / "old")
    assert window.open_project_dir(tmp_path / "old")
    assert not window.project.profile.categorised and window.context.operation() == -1
