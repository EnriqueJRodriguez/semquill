"""The annotation workflow in the main window (offscreen widget tests).

These tests drive the real window, tabs, buttons, choosers and — for dragging —
real Qt mouse events on the list. They are automated, not a manual session by a
person.
"""

from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QPushButton, QSplitter
from rdflib import Graph, URIRef

from semquill.project import workflow as wf

from .conftest import select

ROOT = Path(__file__).parents[2]
MCKG = ROOT / "evaluation" / "reference-materials"
PUB = ROOT / "examples" / "publications"
ZIP = ROOT / "tests" / "fixtures" / "mckg" / "categorised" / "mckg-categorised-profile.zip"
MAPPING = ROOT / "evaluation" / "d93" / "initial-project" / "mappings" / "mapping.json"
SHAPES = ROOT / "configurations" / "mckg" / "shapes" / "mckg-source.strict.shacl.ttl"
EX = "http://example.org/"


def clear_selection(window):
    cursor = window.source_view.textCursor()
    cursor.clearSelection()
    window.source_view.setTextCursor(cursor)


def choose(panel, group, type_):
    panel.group_bar.setCurrentIndex(panel.GROUPS.index(group))
    assert panel.leave_edit_mode()
    panel.type_combo.setCurrentIndex(panel.type_combo.findData(type_))
    assert panel.current_type() == type_ and panel.mode == "create"


def create(w, group, type_, text, occurrence=0):
    panel = w.annotation_panel
    choose(panel, group, type_)
    select(w, 0, text, occurrence)
    assert panel.annotate_button.isEnabled()
    panel.annotate_button.click()
    assert w.messages == [], w.messages
    return w.project.annotation(panel.selected_id())


def visible_texts(widget) -> str:
    return " | ".join(lbl.text() for lbl in widget.findChildren(QLabel) if lbl.isVisibleTo(widget))


@pytest.fixture
def d93(window, tmp_path):
    path = tmp_path / "D93.txt"
    path.write_bytes((MCKG / "D93.txt").read_bytes())
    window.new_project_from_txt(path)
    assert window.import_profile_package(ZIP), window.messages
    assert window.project.mapping is None
    return window


def test_a_and_b_annotate_without_mapping_then_load_it(d93, tmp_path):
    w, panel = d93, d93.annotation_panel
    assert "Mapping: <b>none</b> — you can keep annotating" in w.config_label.text()
    assert panel.group() == wf.ENTITY  # a categorised profile opens on the entities
    # an entity: select, Create entity — the identifier is generated without a mapping
    choose(panel, wf.ENTITY, "person")
    clear_selection(w)
    assert not panel.annotate_button.isEnabled()
    assert "Select a passage" in panel.hint_label.text()
    assert panel.annotate_button.text() == "Create entity"
    person = create(w, wf.ENTITY, "person", "Alffonso Ferrándiz")
    assert person.properties == {"ref": "#person-1"}
    assert w.last_status.startswith("Entity created: Person with identifier #person-1")
    place = create(w, wf.ENTITY, "place", "Fueio")
    assert place.properties == {"ref": "#place-1"}
    # properties: the owner is proposed from the containing entity
    for type_, text in (("given-name", "Alffonso"), ("family-name", "Ferrándiz")):
        choose(panel, wf.PROPERTY, type_)
        assert panel.annotate_button.text() == "Add property"
        select(w, 0, text)
        assert panel.form.identity_choice.currentData() == "#person-1"
        panel.annotate_button.click()
        assert w.messages == []
    # a relation: subject and object chosen, no text selected, no identifier typed
    choose(panel, wf.RELATION, "residence")
    clear_selection(w)
    assert not panel.annotate_button.isEnabled()
    assert "Choose the subject and the object" in panel.hint_label.text()
    subject = panel.form.identity_choice
    subject.setCurrentIndex(subject.findData("#person-1"))
    links = panel.form.input("corresp")
    assert {links.choice.itemData(i) for i in range(links.choice.count())} == {place.id}
    links.choice.setCurrentIndex(0)
    links.add_button.click()
    assert panel.annotate_button.isEnabled() and "shortest passage" in panel.hint_label.text()
    # no alarm about the missing mapping while annotating …
    assert "mapping" not in (panel.kind_label.text() + panel.preview_label.text()).lower()
    assert ("Alffonso Ferrándiz (#person-1) → Residence (relation) → Fueio"
            in panel.preview_label.text())
    # … the reason is given when the preview is asked for
    panel.preview_button.click()
    assert wf.NO_MAPPING_MESSAGE in panel.preview_label.text()
    panel.annotate_button.click()
    assert w.messages == []
    relation = w.project.annotation(panel.selected_id())
    assert relation.annotated_text(w.project.source) == "Alffonso Ferrándiz, morador en Fueio"
    # the identifier is edited; every copy follows
    assert w.rename_entity("#person-1", "#D93P157")
    assert w.rename_entity("#place-1", "#Fuejo")
    assert "consistent" in w.config_label.text()
    # save, close, reopen, TEI
    assert w.save_project_to(tmp_path / "p")
    w.open_project_dir(tmp_path / "p")
    p = w.project
    assert p.mapping is None and len(p.annotations) == 5
    w.generate_tei()
    w.validate_tei()
    assert p.tei_report.conforms and wf.tei_conservation(p, p.tei).conserved
    # B: the mapping is loaded afterwards; annotations are not rebuilt
    before = p.annotations
    w.load_mapping_file(MAPPING)
    assert p.annotations == before
    w.generate_tei()
    w.generate_rdf()
    assert "5 annotation(s) transformed" in w.last_status
    assert "Coverage: 5 transformed, 0 without rule" in w.config_label.text()
    triples = set(p.rdf)
    assert len(triples) == 6 and triples <= set(Graph().parse(MCKG / "D93.ttl"))
    assert (URIRef(EX + "D93P157"), URIRef(EX + "residence"), URIRef(EX + "Fuejo")) in triples
    assert all(p.provenance.for_triple(t) for t in triples)
    w.load_shapes_file(SHAPES)
    w.validate_shacl()
    assert p.shacl_report.conforms
    assert "Transformed (5)" in w.coverage_text()


def test_ordinary_forms_use_researcher_terms_and_the_advanced_view_tei(d93):
    w, panel = d93, d93.annotation_panel
    create(w, wf.ENTITY, "person", "Alffonso Ferrándiz")
    choose(panel, wf.RELATION, "residence")
    labels = visible_texts(panel.properties_box)
    assert "Subject (entity)" in labels and "Object (target entity)" in labels
    for technical in ("Linked annotations", "Entity reference", "Add link"):
        assert technical not in labels
    buttons = {b.text() for b in panel.properties_box.findChildren(QPushButton)}
    assert "Select entity" in buttons and "Add link" not in buttons
    assert "Allowed: Person" in labels and "Allowed: Place" in labels
    # the advanced view lists every type with its element and category, TEI fields
    panel.group_bar.setCurrentIndex(panel.GROUPS.index(panel.ALL))
    items = [panel.type_combo.itemText(i) for i in range(panel.type_combo.count())]
    assert "Person <persName> — entity" in items and "Residence (relation) <rs> — relation" in items
    assert not panel.table.isColumnHidden(panel.COLUMNS.index("Category"))
    assert panel.form.identity_choice is None  # no choosers: TEI attributes directly
    assert "TEI attributes are edited directly" in panel.kind_label.text()


def test_restrictions_block_with_a_comprehensible_message(d93):
    w, panel = d93, d93.annotation_panel
    create(w, wf.ENTITY, "person", "Alffonso Ferrándiz")
    create(w, wf.ENTITY, "place", "Fueio")
    choose(panel, wf.PROPERTY, "family-name")
    owners = panel.form.identity_choice
    assert [owners.itemData(i) for i in range(1, owners.count())] == ["#person-1"]  # no place
    panel.form.input("ref").setText("#place-1")  # typed by hand, against the profile
    select(w, 0, "Grado")
    panel.annotate_button.click()
    assert len(w.messages) == 1
    assert w.messages[0].startswith("Add property: the property was not created:")
    assert "“Family name” accepts only Person as owner" in w.messages[0]
    assert all(a.type != "family-name" for a in w.project.annotations)


def test_dragging_an_entity_onto_another_with_the_mouse(d93):
    """The gesture is driven with real Qt mouse events on the list (press, move
    beyond the drag distance, release over another row)."""
    w, panel = d93, d93.annotation_panel
    person = create(w, wf.ENTITY, "person", "Alffonso Ferrándiz")
    place = create(w, wf.ENTITY, "place", "Fueio")
    choose(panel, wf.ENTITY, "person")
    table, before = panel.table, len(w.project.annotations)
    table.resize(600, 300)

    def centre(annotation):
        return table.visualRect(table.model().index(panel._ids.index(annotation.id), 1)).center()

    viewport = table.viewport()
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     centre(person))
    QTest.mouseMove(viewport, centre(person) + QPoint(30, 0))
    QTest.mouseMove(viewport, centre(place))
    assert table.dragging and table.drop_row == panel._ids.index(place.id)
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                       centre(place))
    assert not table.dragging
    assert panel.group() == wf.RELATION and panel.current_type() == "residence"
    assert len(w.project.annotations) == before  # nothing created by the gesture
    assert panel.form.values() == {"ref": "#person-1", "corresp": f"#{place.id}"}
    assert "Proposed" in panel.kind_label.text()
    clear_selection(w)
    panel.annotate_button.click()
    relation = w.project.annotation(panel.selected_id())
    assert relation.type == "residence" and len(w.project.annotations) == before + 1
    # a plain click still selects (no drag below the drag distance)
    choose(panel, wf.ENTITY, "person")
    QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     centre(place))
    assert panel.selected_id() == place.id


def test_entity_view_shows_everything_and_navigates(d93):
    w, panel = d93, d93.annotation_panel
    person = create(w, wf.ENTITY, "person", "Alffonso Ferrándiz")
    create(w, wf.ENTITY, "place", "Fueio")
    family = create(w, wf.PROPERTY, "family-name", "Ferrándiz")
    panel.select(person.id)
    lines = panel.overview_lines()
    assert lines[:2] == ["Mentions (1)", "“Alffonso Ferrándiz”"]
    assert "Properties (1)" in lines
    assert any(l.startswith("Family name: Ferrándiz → Alffonso Ferrándiz") and "evidence" in l
               for l in lines)
    row = next(i for i in range(panel.overview_list.count())
               if panel.overview_list.item(i).data(Qt.ItemDataRole.UserRole) == family.id)
    panel.overview_list.itemClicked.emit(panel.overview_list.item(row))
    assert panel.selected_id() == family.id and panel.group() == wf.PROPERTY


def test_layout_active_tab_and_resizable_form(d93):
    panel = d93.annotation_panel
    assert "QTabBar::tab:selected" in panel.group_bar.styleSheet()
    assert "font-weight: bold" in panel.group_bar.styleSheet()
    assert isinstance(panel.splitter, QSplitter) and panel.splitter.count() == 2
    assert panel.splitter.widget(0) is panel.table
    assert panel.splitter.widget(1) is panel.properties_scroll
    assert not panel.splitter.childrenCollapsible()


def test_legacy_profiles_are_shown_as_unclassified(window, tmp_path):
    path = tmp_path / "D93.txt"
    path.write_bytes((MCKG / "D93.txt").read_bytes())
    window.new_project_from_txt(path)  # built-in minimal profile: no categories
    panel = window.annotation_panel
    assert panel.group() == panel.ALL
    assert [panel.group_bar.isTabEnabled(i) for i in range(len(panel.GROUPS))] == [
        False, False, False, False, True]
    assert "Legacy profile" in panel.profile_label.text()
    assert "legacy" in window.config_label.text()
    assert "Not available" in panel.group_bar.tabToolTip(0)
    # still usable, as before: TEI attributes edited directly
    panel.type_combo.setCurrentIndex(panel.type_combo.findData("person"))
    select(window, 0, "Alffonso Ferrándiz")
    panel.annotate_button.click()
    assert window.messages == []
    assert window.project.annotations[0].properties == {}  # nothing generated silently


def test_d_the_publications_profile_drives_the_same_interface(window, tmp_path):
    path = tmp_path / "publications.txt"
    path.write_bytes((PUB / "source" / "publications.txt").read_bytes())
    window.new_project_from_txt(path)
    assert window.import_profile_package(PUB / "profile" / "publications-profile.zip"), window.messages
    w, panel = window, window.annotation_panel
    offered = {}
    for group in (wf.ENTITY, wf.PROPERTY, wf.RELATION, wf.MARKUP):
        panel.group_bar.setCurrentIndex(panel.GROUPS.index(group))
        offered[group] = [panel.type_combo.itemText(i) for i in range(panel.type_combo.count())]
    assert offered == {wf.ENTITY: ["Researcher", "Publication", "Institution"],
                       wf.PROPERTY: ["Title", "Year"],
                       wf.RELATION: ["Author of", "Affiliated with", "Cites"],
                       wf.MARKUP: ["Date expression"]}
    ada = create(w, wf.ENTITY, "researcher", "Ada Fernández")
    article = create(w, wf.ENTITY, "publication", "article Linked charters (2021)")
    assert (ada.properties["ref"], article.properties["ref"]) == ("#researcher-1",
                                                                  "#publication-1")
    choose(panel, wf.PROPERTY, "year")
    assert "Allowed: Publication" in visible_texts(panel.properties_box)
    assert "must be a valid integer" in visible_texts(panel.properties_box)
    select(w, 0, "2021")
    assert panel.form.identity_choice.currentData() == "#publication-1"
    panel.annotate_button.click()
    assert w.messages == []
    # a non-integer year is refused with the reason
    choose(panel, wf.PROPERTY, "year")
    panel.form.input("ref").setText("#publication-1")
    select(w, 0, "Linked")
    panel.annotate_button.click()
    assert "is not a valid integer" in w.messages[-1]
    w.messages.clear()
    choose(panel, wf.RELATION, "author-of")
    panel.form.identity_choice.setCurrentIndex(panel.form.identity_choice.findData(
        "#researcher-1"))
    links = panel.form.input("corresp")
    assert {links.choice.itemData(i) for i in range(links.choice.count())} == {article.id}
    links.add_button.click()
    clear_selection(w)
    panel.annotate_button.click()
    assert w.messages == []
    assert w.project.annotation(panel.selected_id()).annotated_text(w.project.source) == (
        "Ada Fernández, researcher at the University of Valladolid, is the author of the "
        "article Linked charters (2021)")
