"""The semantic annotation workspace (offscreen widget tests).

They drive the real window, buttons, choosers and, for dragging, real Qt mouse
events on the entity list. They are automated: they are not a manual session by
a person.
"""

from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QPushButton, QSplitter

from semquill.project import semantic as sem
from semquill.project import workflow as wf

from .conftest import select

ROOT = Path(__file__).parents[2]
MCKG = ROOT / "evaluation" / "reference-materials"
PUB = ROOT / "examples" / "publications"
ZIP = ROOT / "tests" / "fixtures" / "mckg" / "semantic" / "mckg-semantic-profile.zip"
MAPPING = ROOT / "evaluation" / "d93" / "initial-project" / "mappings" / "mapping.json"
SHAPES = ROOT / "configurations" / "mckg" / "shapes" / "mckg-source.strict.shacl.ttl"
TECHNICAL = ("@ref", "@corresp", "<rs", "<persName", "All types", "Unclassified",
             "unclassified", "Linked annotations", "No mapping rule", "mapping rule")


def visible_text(widget) -> str:
    texts = [lbl.text() for lbl in widget.findChildren(QLabel) if lbl.isVisibleTo(widget)]
    texts += [b.text() for b in widget.findChildren(QPushButton) if b.isVisibleTo(widget)]
    return " | ".join(texts)


@pytest.fixture
def d93(window, tmp_path):
    path = tmp_path / "D93.txt"
    path.write_bytes((MCKG / "D93.txt").read_bytes())
    assert window.new_semantic_project(path, ZIP), window.messages
    window.resize(1300, 820)
    window.show()
    return window


def create_entity(w, text, type_, occurrence=0):
    select(w, 0, text, occurrence)
    bar = w.context.selection_bar
    assert bar.isVisible() and bar.create_button.isEnabled()
    bar.create_button.click()
    form = w.context.entity_form
    assert w.context.entity_stack.currentWidget() is form
    assert form.name_edit.text() == text  # name proposed from the selection
    form.type_combo.setCurrentIndex(form.type_combo.findData(type_))
    form.create_button.click()
    assert w.messages == [], w.messages
    return sem.model(w.project).entity(w._entity_key)


def add_property(w, text, type_):
    select(w, 0, text)
    w.context.selection_bar.property_button.click()
    editor = w.context.properties
    editor.type_combo.setCurrentIndex(editor.type_combo.findData(type_))
    assert editor.save_button.isEnabled(), editor.hint.text()
    editor.save_button.click()
    assert w.messages == [], w.messages


# --- A: start, workspace, navigation ---------------------------------------------
def test_new_project_starts_on_entities_with_the_basic_profile_and_no_mapping(window, tmp_path):
    path = tmp_path / "letter.txt"
    path.write_text("Maria Ruiz vivía en Toledo.", encoding="utf-8")
    assert window.new_semantic_project(path)
    p = window.project
    assert p.profile.id == "basic-semantic" and p.profile.categorised  # not the legacy one
    assert p.mapping is None
    assert window.workspace_tabs.currentWidget() is window.annotate_page
    assert window.context.operation() == 0  # Entities
    assert [window.context.nav.tabText(i) for i in range(window.context.nav.count())] == [
        "Entities", "Properties", "Relations"]
    assert "No entities yet" in window.context.empty.text()
    assert "RDF mapping: not configured" in window.status_line.text()
    assert "Profile: Basic semantic annotation" in window.status_line.text()


def test_three_resizable_zones_and_a_collapsible_explorer(d93):
    w = d93
    split = w.work_split
    assert isinstance(split, QSplitter) and split.count() == 3
    assert [split.widget(i) for i in range(3)] == [w.explorer, w.source_view, w.context]
    assert split.isCollapsible(0) and not split.isCollapsible(1)
    w.explorer_action.setChecked(False)
    w.explorer_action.trigger()  # checked again → shown
    w.explorer_action.trigger()  # unchecked → collapsed
    assert split.sizes()[0] == 0 and split.sizes()[1] > 0
    w.explorer_action.trigger()
    assert split.sizes()[0] > 0


def test_legacy_profile_shows_a_notice_and_keeps_the_advanced_editor(window, tmp_path):
    path = tmp_path / "D93.txt"
    path.write_bytes((MCKG / "D93.txt").read_bytes())
    window.new_project_from_txt(path)  # the legacy built-in profile
    c = window.context
    assert not window.project.profile.categorised
    assert "legacy profile" in c.notice.text() and not c.notice.isHidden()
    assert not c.notice_buttons.isHidden()
    assert c.operation() == -1 and c.pages.currentWidget() is c.advanced_page
    assert window.annotation_panel.parent() is not None  # the advanced annotation editor is still there
    assert not window.create_entity_action.isEnabled()
    assert window.import_profile_package(ZIP)  # a categorised profile can be chosen
    assert c.notice.isHidden() and c.operation() == 0


# --- B: entities --------------------------------------------------------------------
def test_create_entity_from_a_selection_then_its_card(d93):
    w = d93
    person = create_entity(w, "Alffonso Ferrándiz", "person")
    assert person.identity == "#person-1"  # generated, never asked
    assert w.explorer.selected_key() == person.key
    card = w.context.card
    assert w.context.entity_stack.currentWidget() is card
    assert card.title.text() == "Alffonso Ferrándiz" and "1 mention" in card.subtitle.text()
    assert card.add_property_button.isEnabled() and card.add_relation_button.isEnabled()
    assert card.identifier_label.text() == "#person-1" and card.details.isHidden()
    assert w.last_status.startswith("Entity created: Person “Alffonso Ferrándiz”")
    assert not w.source_view.textCursor().hasSelection()  # the passage was consumed
    assert w.source_view.marked_targets == [w.project.annotation(person.mentions[0]).target]


def test_second_mention_is_linked_to_the_existing_entity(d93):
    w = d93
    text = w.project.source.blocks[0].text
    assert text.count("Alffonso") >= 2
    person = create_entity(w, "Alffonso Ferrándiz", "person")
    select(w, 0, "Alffonso", 1)
    w.context.selection_bar.link_button.click()
    link = w.context.link_form
    assert w.context.entity_stack.currentWidget() is link
    link.search.setText("ferr")
    assert link.list.count() == 1 and link.selected_key() == person.key
    link.link_button.click()
    entity = sem.model(w.project).entity(person.key)
    assert len(entity.mentions) == 2 and w.messages == []
    assert "2 mentions" in w.context.card.subtitle.text()
    assert w.context.card.mentions_list.count() == 2


def test_entity_without_mention_from_the_explorer(d93):
    w = d93
    w.explorer.new_button.click()
    form = w.context.entity_form
    assert form.without_mention and form.link_button.isHidden()
    types = [form.type_combo.itemData(i) for i in range(form.type_combo.count())]
    assert set(types) == {"sale", "compensation", "death"}  # as declared by the profile
    form.type_combo.setCurrentIndex(form.type_combo.findData("compensation"))
    assert not form.create_button.isEnabled()  # a name is needed
    form.name_edit.setText("Compensation (D93)")
    form.create_button.click()
    entity = sem.model(w.project).entity(w._entity_key)
    assert not entity.has_mention and w.project.annotations == ()
    assert "no mention in the text" in w.context.card.subtitle.text()
    assert "no mention" in w.explorer.list.item(0).text()
    assert w.explorer.list.item(0).font().italic()


def test_explorer_search_and_type_filter(d93):
    w = d93
    create_entity(w, "Alffonso Ferrándiz", "person")
    create_entity(w, "Fueio", "place")
    ex = w.explorer
    assert ex.list.count() == 2 and ex.summary.text() == "2 entities."
    ex.search.setText("fue")
    assert ex.list.count() == 1 and "Fueio" in ex.list.item(0).text()
    ex.search.clear()
    ex.type_filter.setCurrentIndex(ex.type_filter.findData("person"))
    assert ex.list.count() == 1 and "1 of 2" in ex.summary.text()


def test_rename_and_delete_with_dependencies(d93):
    w = d93
    person = create_entity(w, "Alffonso Ferrándiz", "person")
    add_property(w, "Alffonso", "given-name")
    w.select_entity(person.key)
    card = w.context.card
    card.name_edit.setText("Alfonso Ferrández (normalised)")
    card.rename_button.click()
    assert sem.model(w.project).entity(person.key).label == "Alfonso Ferrández (normalised)"
    asked = []
    w.confirm = lambda title, question: asked.append(question) or True
    card.delete_button.click()
    assert "depend on it" in asked[0] and "Given name" in asked[0]
    assert w.project.annotations == () and w.project.records == ()


# --- C: properties and relations ------------------------------------------------------
def test_property_from_a_selection_inside_a_mention_proposes_the_owner(d93):
    w = d93
    person = create_entity(w, "Alffonso Ferrándiz", "person")
    select(w, 0, "Ferrándiz")
    w.context.selection_bar.property_button.click()
    editor = w.context.properties
    assert w.context.operation() == 1
    assert editor.owner.key() == person.key  # the only entity containing the passage
    types = [editor.type_combo.itemData(i) for i in range(editor.type_combo.count())]
    assert types == ["given-name", "family-name", "nickname"]  # the profile's, for a person
    assert editor.passage_label.text() == "“Ferrándiz”"
    editor.type_combo.setCurrentIndex(editor.type_combo.findData("family-name"))
    editor.save_button.click()
    (prop,) = sem.assertions(w.project, wf.PROPERTY)
    assert prop.text == "Family name: Ferrándiz → Alffonso Ferrándiz"
    assert w.context.card.properties_list.count() == 1  # back on the card


def test_property_without_an_owner_creates_it_without_losing_the_property(d93):
    w = d93
    select(w, 0, "Fueio")
    w.context.selection_bar.property_button.click()
    editor = w.context.properties
    assert editor.owner.key() is None and not editor.save_button.isEnabled()
    assert "Choose the entity" in editor.hint.text()
    assert editor.create_owner_button.isVisible()
    editor.create_owner_button.click()  # the selection is still “Fueio”
    form = w.context.entity_form
    assert "return to the property" in form.passage_label.text()
    form.type_combo.setCurrentIndex(form.type_combo.findData("place"))
    form.create_button.click()
    assert w.context.operation() == 1 and editor.form.isVisible()
    place = sem.model(w.project).entities[0]
    assert editor.owner.key() == place.key and editor.passage == "Fueio"


def test_normalised_value_is_typed(window, tmp_path):
    path = tmp_path / "letter.txt"
    path.write_text("La venta se hizo el 12 de marzo de 1250.", encoding="utf-8")
    window.new_semantic_project(path)
    window.open_entity_form_without_mention()
    form = window.context.entity_form
    form.name_edit.setText("The sale")
    form.create_button.click()
    event = sem.model(window.project).entities[0]
    select(window, 0, "12 de marzo de 1250")
    window.open_property_form(event.key)
    editor = window.context.properties
    editor.type_combo.setCurrentIndex(editor.type_combo.findData("date"))
    assert editor.normalised.isVisibleTo(editor.form)
    editor.normalised.line.setText("12/03/1250")
    assert not editor.save_button.isEnabled() and "not a valid date" in editor.hint.text()
    editor.normalised.line.setText("1250-03-12")
    editor.save_button.click()
    (date,) = window.project.annotations
    assert date.properties == {"ref": "#event-1", "when": "1250-03-12"}
    assert date.annotated_text(window.project.source) == "12 de marzo de 1250"


def test_relation_from_the_card_with_restrictions_and_automatic_evidence(d93):
    w = d93
    person = create_entity(w, "Alffonso Ferrándiz", "person")
    place = create_entity(w, "Fueio", "place")
    w.select_entity(person.key)
    w.context.card.add_relation_button.click()
    editor = w.context.relations
    assert w.context.operation() == 2 and editor.subject.key() == person.key
    editor.object.choose(place.key)
    types = [editor.type_combo.itemData(i) for i in range(editor.type_combo.count())]
    assert types == ["residence"]  # person → place: only what the profile allows
    assert "morador en Fueio" in editor.evidence_label.text()  # passage mentioning both
    assert "<b>Alffonso Ferrándiz</b> → Residence" in editor.statement.text()
    editor.save_button.click()
    (rel,) = sem.assertions(w.project, wf.RELATION)
    assert rel.text == "Alffonso Ferrándiz → Residence (relation) → Fueio"
    assert w.messages == []


def test_creating_the_object_from_the_relation_editor_keeps_the_relation(d93):
    w = d93
    w.explorer.new_button.click()
    form = w.context.entity_form
    form.type_combo.setCurrentIndex(form.type_combo.findData("compensation"))
    form.name_edit.setText("Compensation (D93)")
    form.create_button.click()
    event = sem.model(w.project).entity(w._entity_key)
    w.context.card.add_relation_button.click()
    editor = w.context.relations
    editor._participants_changed("transferor")
    select(w, 0, "E yo por esta razón dovos")
    editor.use_selection_button.click()
    select(w, 0, "Alffonso Ferrándiz")
    editor.create_object_button.click()  # the person does not exist yet
    form = w.context.entity_form
    assert w.context.entity_stack.currentWidget() is form
    assert "return to the relation" in form.passage_label.text()
    form.type_combo.setCurrentIndex(form.type_combo.findData("person"))
    form.create_button.click()
    # back on the relation, subject, type and evidence kept, the new person as object
    assert w.context.operation() == 2 and editor.form.isVisible()
    person = next(e for e in sem.model(w.project).entities if e.annotation_type == "person")
    assert (editor.subject.key(), editor.current_type(), editor.object.key()) == (
        event.key, "transferor", person.key)
    assert editor.passage == "E yo por esta razón dovos"
    editor.save_button.click()
    (rel,) = sem.assertions(w.project, wf.RELATION)
    assert rel.text.startswith("Compensation (D93) → Transferor")


def test_dragging_an_entity_onto_another_proposes_a_relation(d93):
    """Real Qt mouse events on the entity list: press, move beyond the drag distance,
    release over another entity. Nothing is created by the gesture."""
    w = d93
    person = create_entity(w, "Alffonso Ferrándiz", "person")
    place = create_entity(w, "Fueio", "place")
    w.select_entity(None)
    lst = w.explorer.list
    lst.resize(260, 300)

    def centre(key):
        return lst.visualItemRect(lst.item(w.explorer.row_of(key))).center()

    before = len(w.project.annotations)
    viewport = lst.viewport()
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     centre(person.key))
    QTest.mouseMove(viewport, centre(person.key) + QPoint(0, 12))
    QTest.mouseMove(viewport, centre(place.key))
    assert lst.dragging and lst.drop_key == place.key
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                       centre(place.key))
    assert not lst.dragging and len(w.project.annotations) == before
    editor = w.context.relations
    assert w.context.operation() == 2
    assert (editor.subject.key(), editor.object.key()) == (person.key, place.key)
    assert "Proposed relation" in w.last_status
    # the selector alternative remains: a plain click only selects
    QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     centre(place.key))
    assert w.explorer.selected_key() == place.key


def test_selection_actions_are_also_in_the_context_menu_and_menus(d93):
    w = d93
    texts = [a.text() for a in w.source_view.selection_actions]
    assert texts[:3] == ["Create entity from selection…",
                         "Link selection to an existing entity…", "Add property…"]
    assert w.create_entity_action.shortcut().toString() == "Ctrl+E"
    assert w.without_mention_action.shortcut().toString() == "Ctrl+Shift+E"


# --- D: export ----------------------------------------------------------------------
def test_export_tei_check_then_rdf_with_triple_origins(d93):
    w = d93
    person = create_entity(w, "Alffonso Ferrándiz", "person")
    add_property(w, "Alffonso", "given-name")
    w.explorer.new_button.click()
    form = w.context.entity_form
    form.type_combo.setCurrentIndex(form.type_combo.findData("compensation"))
    form.name_edit.setText("Compensation (D93)")
    form.create_button.click()
    w.check_tei_export()
    assert w.workspace_tabs.currentWidget() is w.export_page
    assert w.tabs.currentWidget() is w.tei_view
    assert "Conservation: every entity" in w.export_label.text()
    assert "1 entity register entry" in w.export_label.text()
    assert w.project.tei_report.conforms
    w.load_mapping_file(MAPPING)
    w.generate_rdf()
    assert w.messages == [], w.messages
    view = w.triple_view
    assert view.table.rowCount() == len(w.project.rdf) > 0
    row = next(i for i, t in enumerate(view.triples) if "givenName" in str(t[1]))
    view.select_triple(row)
    html = view.origin.toHtml()
    assert "Given name" in html and "Alffonso" in html and "given-name" in html
    row = next(i for i, t in enumerate(view.triples) if str(t[0]).endswith("compensation-1"))
    view.select_triple(row)
    assert "without mention" in view.origin.toPlainText()
    w.coverage_action.setEnabled(True)
    assert "without mention" in w.coverage_text()


def test_crossing_passages_are_accepted_and_reported(d93):
    w = d93
    person = create_entity(w, "Alffonso Ferrándiz", "person")
    text = w.project.source.blocks[0].text
    start = text.index("Ferrándiz")
    from semquill.domain.annotation import Target
    w.source_view.select_target(Target("b1", start, start + len("Ferrándiz, morador")))
    w.open_property_form(person.key)
    editor = w.context.properties
    editor.type_combo.setCurrentIndex(editor.type_combo.findData("nickname"))
    editor.save_button.click()
    assert w.messages == [] and w.project.crossing()
    w.check_tei_export()
    assert "cross other passages" in w.export_label.text()
    assert "Conservation: every entity" in w.export_label.text()
    assert w.project.tei_report.conforms


def test_save_close_reopen_keeps_the_navigation_context(d93, tmp_path):
    w = d93
    person = create_entity(w, "Alffonso Ferrándiz", "person")
    w.show_operation(1)
    assert w.save_project_to(tmp_path / "proj")
    assert "saved" in w.status_line.text()
    assert w.open_project_dir(tmp_path / "proj")
    assert w._entity_key == person.key and w.context.operation() == 1
    assert "Project opened with its profile “MCKG charters (categorised, semantic schema)” version 2" \
        in w.last_status


def test_missing_profile_is_named_and_can_be_located(window, tmp_path):
    import shutil
    path = tmp_path / "D93.txt"
    path.write_bytes((MCKG / "D93.txt").read_bytes())
    window.new_semantic_project(path, ZIP)
    window.save_project_to(tmp_path / "proj")
    shutil.rmtree(tmp_path / "proj" / "profile")
    assert not window.open_project_dir(tmp_path / "proj")
    assert "mckg-categorised" in window.messages[-1] and "version 2" in window.messages[-1]
    window.messages.clear()
    assert window.open_project_dir(tmp_path / "proj", ZIP)
    assert window.project.profile.version == "2"
    other = ROOT / "tests" / "fixtures" / "mckg" / "categorised" / "mckg-categorised-profile.zip"
    shutil.rmtree(tmp_path / "proj" / "profile", ignore_errors=True)
    assert not window.open_project_dir(tmp_path / "proj", other)  # never another version
    assert "does not match" in window.messages[-1]


def test_ordinary_workspace_shows_no_technical_terms(d93):
    w = d93
    person = create_entity(w, "Alffonso Ferrándiz", "person")
    place = create_entity(w, "Fueio", "place")
    for operation in (0, 1, 2):
        w.show_operation(operation)
        if operation == 1:
            w.open_property_form(person.key)
        if operation == 2:
            w.open_relation_form(person.key, place.key)
        shown = visible_text(w.context) + " | " + visible_text(w.explorer) + \
            " | " + w.status_line.text()
        for term in TECHNICAL:
            assert term not in shown, (operation, term, shown)


def test_publications_profile_in_the_same_workspace(window, tmp_path):
    path = tmp_path / "publications.txt"
    path.write_bytes((PUB / "source" / "publications.txt").read_bytes())
    assert window.new_semantic_project(path, PUB / "profile" / "publications-profile.zip")
    window.resize(1300, 820)
    window.show()
    ada = create_entity(window, "Ada Fernández", "researcher")
    article = create_entity(window, "article Linked charters (2021)", "publication")
    add_property(window, "2021", "year")
    window.open_relation_form(ada.key, article.key)
    editor = window.context.relations
    assert [editor.type_combo.itemData(i) for i in range(editor.type_combo.count())] == [
        "author-of"]
    editor.save_button.click()
    assert window.messages == []
    window.check_tei_export()
    assert window.project.tei_report.conforms
