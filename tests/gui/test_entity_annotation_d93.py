"""Entities, attributes and relations in the main window, on D93.

Automated widget tests (offscreen Qt): they drive the real panel, buttons and
choosers. They are not a manual GUI session.

The categories come from the profile (the categorised MCKG profile; the linked
package has unclassified legacy types), "attributes" are "properties", the panel
does not warn about missing mapping rules while annotating, and an initial D93
project is read in these terms after its profile is replaced through the GUI.
"""

from pathlib import Path

import pytest
from rdflib import URIRef

from semquill.project.workflow import ENTITY, PROPERTY, RELATION

from .conftest import select

ROOT = Path(__file__).parents[2]
MCKG = ROOT / "evaluation" / "reference-materials"
ZIP = ROOT / "tests" / "fixtures" / "mckg" / "categorised" / "mckg-categorised-profile.zip"
MAPPING = ROOT / "evaluation" / "d93" / "initial-project" / "mappings" / "mapping.json"
SHAPES = ROOT / "configurations" / "mckg" / "shapes" / "mckg-source.strict.shacl.ttl"
EX = "http://example.org/"


@pytest.fixture
def d93(window, tmp_path):
    path = tmp_path / "D93.txt"
    path.write_bytes((MCKG / "D93.txt").read_bytes())
    window.new_project_from_txt(path)
    assert window.import_profile_package(ZIP), window.messages
    window.load_mapping_file(MAPPING)
    window.load_shapes_file(SHAPES)
    assert window.messages == []
    return window


def clear_selection(window):
    cursor = window.source_view.textCursor()
    cursor.clearSelection()
    window.source_view.setTextCursor(cursor)


def choose(panel, group, type_):
    """What the user does: pick the tab, leave the selected annotation, pick the type."""
    panel.group_bar.setCurrentIndex(panel.GROUPS.index(group))
    assert panel.leave_edit_mode()
    panel.type_combo.setCurrentIndex(panel.type_combo.findData(type_))
    assert panel.current_type() == type_ and panel.mode == "create"


def annotate_entity(w, text, type_, occurrence=0):
    panel = w.annotation_panel
    choose(panel, ENTITY, type_)
    select(w, 0, text, occurrence)
    panel.annotate_button.click()
    assert w.messages == [], w.messages
    return w.project.annotation(panel.selected_id())


def test_profile_zip_shows_entities_attributes_and_relations(d93):
    panel = d93.annotation_panel
    assert d93.project.profile.id == "mckg-categorised"
    offered = {}
    for group in (ENTITY, PROPERTY, RELATION):
        panel.group_bar.setCurrentIndex(panel.GROUPS.index(group))
        offered[group] = {panel.type_combo.itemData(i) for i in range(panel.type_combo.count())}
    assert {"person", "place", "occupation"} <= offered[ENTITY]
    assert offered[PROPERTY] == {"given-name", "family-name", "nickname"}
    assert {"residence", "transferor", "employer"} <= offered[RELATION]
    assert not offered[ENTITY] & offered[RELATION]
    choose(panel, RELATION, "residence")
    assert "relation" in panel.kind_label.text() and "ex:residence" in panel.kind_label.text()


def test_d93_walkthrough_from_gui_to_rdf_and_shacl(d93, tmp_path):
    w, panel = d93, d93.annotation_panel
    # 1. an entity without typing an identifier
    person = annotate_entity(w, "Alffonso Ferrándiz", "person")
    assert person.properties["ref"] == "#person-1"
    assert panel.form.identity_choice is not None and panel.form.rename_button.isEnabled()
    # 2. the identifier edited to the reference one, everywhere
    assert w.rename_entity("#person-1", "#D93P157")
    assert w.project.annotation(person.id).properties["ref"] == "#D93P157"
    place = annotate_entity(w, "Fueio", "place")
    assert w.rename_entity(place.properties["ref"], "#Fuejo")
    # 3. a second mention linked to the same entity through the chooser
    choose(panel, ENTITY, "person")
    combo = panel.form.identity_choice
    combo.setCurrentIndex(combo.findData("#D93P157"))
    assert panel.form.input("ref").text() == "#D93P157"
    select(w, 0, "Alffonso Ferrándiz", 1)  # the second occurrence of the name
    panel.annotate_button.click()
    second = w.project.annotation(panel.selected_id())
    assert second.properties["ref"] == "#D93P157"
    assert len(next(e for e in panel.entity_list if e.identity == "#D93P157").mentions) == 2
    # 4. a property: the owner is suggested from the containing entity
    choose(panel, PROPERTY, "family-name")
    select(w, 0, "Ferrándiz")
    assert panel.form.input("ref").text() == "#D93P157"  # suggestion, still editable
    assert panel.form.identity_choice.currentData() == "#D93P157"
    panel.annotate_button.click()
    family = w.project.annotation(panel.selected_id())
    assert family.properties["ref"] == "#D93P157" and person.target.contains(family.target)
    assert "Family name: Ferrándiz → Alffonso Ferrándiz" in panel.table.item(
        panel._ids.index(family.id), 4).text()
    # 5. a relation chosen with subject and object selectors, no identifier typed
    choose(panel, RELATION, "residence")
    clear_selection(w)
    subject = panel.form.identity_choice
    subject.setCurrentIndex(subject.findData("#D93P157"))
    links = panel.form.input("corresp")
    offered = {links.choice.itemData(i) for i in range(links.choice.count())}
    assert offered == {place.id}  # the profile allows only places as objects
    links.choice.setCurrentIndex(links.choice.findData(place.id))
    links.add_button.click()
    preview = panel.preview_label.text()
    assert "Alffonso Ferrándiz (#D93P157) → ex:residence → Fueio" in preview
    assert "ex:D93P157 ex:residence ex:Fuejo ." in preview
    panel.annotate_button.click()
    assert w.messages == [], w.messages
    relation = w.project.annotation(panel.selected_id())
    assert relation.annotated_text(w.project.source) == "Alffonso Ferrándiz, morador en Fueio"
    assert relation.properties == {"ref": "#D93P157", "corresp": f"#{place.id}"}
    # 6. the entity shows its mentions, attributes and relations
    panel.select(person.id)
    overview = " | ".join(panel.overview_lines())
    assert "Ferrándiz" in overview and "Residence" in overview
    # 7. save, reopen, TEI, RDF, SHACL, provenance
    assert w.save_project_to(tmp_path / "project")
    w.open_project_dir(tmp_path / "project")
    p = w.project
    assert {a.id: dict(a.properties) for a in p.annotations} == {
        person.id: {"ref": "#D93P157"}, second.id: {"ref": "#D93P157"},
        place.id: {"ref": "#Fuejo"}, family.id: {"ref": "#D93P157"},
        relation.id: {"ref": "#D93P157", "corresp": f"#{place.id}"}}
    w.generate_tei()
    w.validate_tei()
    assert p.tei_report.conforms
    w.generate_rdf()
    triples = set(p.rdf)
    residence = (URIRef(EX + "D93P157"), URIRef(EX + "residence"), URIRef(EX + "Fuejo"))
    assert residence in triples
    record = p.provenance.for_triple(residence)[0]
    assert (record.annotation_id, record.target_annotation_id) == (relation.id, place.id)
    from rdflib import Graph
    assert len(triples) == 5 and triples <= set(Graph().parse(MCKG / "D93.ttl"))  # reference
    assert all(p.provenance.for_triple(t) for t in triples)  # every triple traced
    w.validate_shacl()
    assert p.shacl_report.conforms and not p.shacl_report.results


def test_identifier_change_is_refused_for_a_duplicate(d93):
    annotate_entity(d93, "Alffonso Ferrándiz", "person")
    annotate_entity(d93, "Taresa Díaz", "person")
    assert not d93.rename_entity("#person-1", "#person-2")
    assert any("already the identifier" in m for m in d93.messages)
    assert {a.properties["ref"] for a in d93.project.annotations} == {"#person-1", "#person-2"}


def test_missing_mapping_is_said_not_invented(d93):
    panel = d93.annotation_panel
    d93.load_mapping_file(ROOT / "tests" / "fixtures" / "mckg" / "typed-d77" / "mapping-baseline.json")
    person = annotate_entity(d93, "Alffonso Ferrándiz", "person", 0)
    choose(panel, RELATION, "employer")  # not in the D77 baseline mapping
    assert "No mapping rule" not in panel.kind_label.text()  # no alarm while annotating
    select(d93, 0, "morador")
    panel.form.input("ref").setText(person.properties["ref"])
    panel.preview_button.click()
    assert "has no rule for “Employer (relation)”" in panel.preview_label.text()


def test_groups_filter_the_list_and_follow_the_selection(d93):
    panel = d93.annotation_panel
    person = annotate_entity(d93, "Alffonso Ferrándiz", "person")
    panel.group_bar.setCurrentIndex(panel.GROUPS.index(PROPERTY))
    assert panel.table.isRowHidden(panel._ids.index(person.id))
    assert panel.select(person.id)  # selecting shows its group
    assert panel.group() == ENTITY and not panel.table.isRowHidden(panel._ids.index(person.id))


def test_dropping_an_entity_on_another_proposes_the_same_relation(d93):
    """P2: the drop handler opens the ordinary relation editor; the drag gesture
    itself (mouse movement) is not simulated here."""
    w, panel = d93, d93.annotation_panel
    person = annotate_entity(w, "Alffonso Ferrándiz", "person")
    w.rename_entity(person.properties["ref"], "#D93P157")
    place = annotate_entity(w, "Fueio", "place")
    w.rename_entity(place.properties["ref"], "#Fuejo")
    before = len(w.project.annotations)
    panel.table.row_dropped.emit(panel._ids.index(person.id), panel._ids.index(place.id))
    assert panel.group() == RELATION and panel.mode == "create"
    assert len(w.project.annotations) == before  # nothing created by the drop
    assert "Proposed" in panel.kind_label.text()
    assert panel.compatible_relations(person.id, place.id) == ["residence"]  # the profile
    panel.type_combo.setCurrentIndex(panel.type_combo.findData("residence"))  # the user chooses
    assert panel.form.values() == {"ref": "#D93P157", "corresp": f"#{place.id}"}
    clear_selection(w)
    panel.annotate_button.click()
    relation = w.project.annotation(panel.selected_id())
    assert relation.type == "residence"
    assert relation.annotated_text(w.project.source) == "Alffonso Ferrándiz, morador en Fueio"
    assert dict(relation.properties) == {"ref": "#D93P157", "corresp": f"#{place.id}"}
    # cancelling: another tab, no side effects
    panel.table.row_dropped.emit(panel._ids.index(person.id), panel._ids.index(place.id))
    panel.group_bar.setCurrentIndex(panel.GROUPS.index(ENTITY))
    assert len(w.project.annotations) == before + 1


def test_initial_project_opens_and_reads_as_entities_and_relations(window, tmp_path):
    import shutil
    from rdflib import Graph
    src = ROOT / "evaluation" / "d93" / "initial-project"
    shutil.copytree(src, tmp_path / "p")
    window.open_project_dir(tmp_path / "p")
    panel = window.annotation_panel
    assert window.messages == []
    assert "Legacy profile" in panel.profile_label.text()  # not classified silently
    assert not panel.group_bar.isTabEnabled(panel.GROUPS.index(ENTITY))
    assert window.import_profile_package(ZIP), window.messages  # the migration, in the GUI
    reads = {panel._ids[r]: panel.table.item(r, 4).text() for r in range(panel.table.rowCount())}
    assert reads["ann-d93-r07"] == "Alffonso Ferrándiz → Residence (relation) → Fueio"
    assert reads["ann-d93-003"] == "Family name: Ferrándiz → Alffonso Ferrándiz"
    window.generate_tei()
    window.generate_rdf()
    from semquill.project.persistence import open_project
    initial = open_project(src)  # the same annotations with their own mapping
    initial.generate_tei()
    committed = initial.generate_rdf().graph
    assert window.project.rdf.isomorphic(committed)


def test_field_usage_lists_only_the_rules_of_the_type(d93):
    panel = d93.annotation_panel
    choose(panel, RELATION, "residence")
    usage = panel.form.mapping_usage("ref")
    assert "relation-residence" in usage
    assert "relation-employer" not in usage and "family-name" not in usage
