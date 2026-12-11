"""Enriched MCKG profile (version 4) in the workspace: the new kinship, prosopographic
and location types are offered by the ordinary editors, only between allowed entity
types; a relation made in the editor is saved, reopened and mapped (offscreen widget
tests; not a manual session)."""

import shutil
from pathlib import Path

from rdflib import URIRef

from semquill.project import semantic as sem

from .conftest import select

ROOT = Path(__file__).parents[2]
SYN = ROOT / "examples" / "prosopography"
EX = "http://example.org/"


def open_synthetic(window, tmp_path):
    shutil.copytree(SYN / "project", tmp_path / "project")
    assert window.open_project_dir(tmp_path / "project"), window.messages
    return sem.model(window.project)


def combo_data(combo):
    return [combo.itemData(i) for i in range(combo.count())]


def combo_texts(combo):
    return [combo.itemText(i) for i in range(combo.count())]


def test_new_types_are_offered_only_between_allowed_entities(window, tmp_path):
    m = open_synthetic(window, tmp_path)
    martin, sancha = m.entity_with_identity("#SynP2"), m.entity_with_identity("#SynP5")
    toro = m.entity_with_identity("#Toro")
    window.open_relation_form(martin.key, sancha.key)
    editor = window.context.relations
    persons = combo_data(editor.type_combo)
    assert {"child", "sibling", "relative", "spouse", "father", "mother"} <= set(persons)
    assert "works-in" not in persons and "residence" not in persons
    assert {"Child (relation)", "Sibling (relation)", "Relative (relation)"} <= set(
        combo_texts(editor.type_combo))
    window.open_relation_form(martin.key, toro.key)
    assert set(combo_data(editor.type_combo)) == {"residence", "works-in"}
    assert "Work location (relation)" in combo_texts(editor.type_combo)
    window.open_property_form(martin.key)
    texts = combo_texts(window.context.properties.type_combo)
    assert {"Given name", "Family name", "Nickname", "Title", "Regnal ordinal"} <= set(texts)


def test_relation_made_in_the_editor_is_saved_reopened_and_mapped(window, tmp_path):
    m = open_synthetic(window, tmp_path)
    pero, martin = m.entity_with_identity("#SynP3"), m.entity_with_identity("#SynP2")
    before = len(window.project.annotations)
    select(window, 1, "fijo de Pero Martínez")
    window.open_relation_form(pero.key, martin.key, use_selection=True)
    editor = window.context.relations
    editor.type_combo.setCurrentIndex(editor.type_combo.findData("child"))
    editor.save_button.click()
    assert window.messages == [], window.messages
    assert len(window.project.annotations) == before + 1
    assert window.save_project_to(tmp_path / "saved")
    assert window.open_project_dir(tmp_path / "saved"), window.messages
    assert len(window.project.annotations) == before + 1
    window.export_rdf()
    graph = window.project.rdf
    assert (URIRef(EX + "SynP3"), URIRef(EX + "child"), URIRef(EX + "SynP2")) in graph
    assert window.project.shacl_report.conforms
    assert "100%" in window.traceability_state()[1]
