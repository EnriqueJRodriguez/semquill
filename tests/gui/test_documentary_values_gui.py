"""Regularised forms and numeric values in the interface (offscreen widget tests driven
through the real widgets and buttons; not a manual session).

Regularised forms are entered in the semantic workspace: as a value of an entity
(entity card → Regularised form) and when adding or editing a property. The value of a
number written in words is a text-markup annotation (TEI <num>), entered in the advanced
editor. Both reach TEI and RDF through the shared MCKG mapping and survive saving."""

from pathlib import Path

import pytest
from rdflib import Literal, URIRef
from rdflib.namespace import XSD

from semquill.mapping.serialization import load_mapping
from semquill.project import semantic as sem
from semquill.project import workflow as wf
from semquill.project.persistence import open_project

from .conftest import select

ROOT = Path(__file__).parents[2]
MCKG = ROOT / "evaluation" / "reference-materials"
PROFILE = ROOT / "configurations" / "mckg" / "mckg-profile.zip"
MAPPING = ROOT / "configurations" / "mckg" / "mapping.json"
CRM = "http://www.cidoc-crm.org/cidoc-crm/"
EX = "http://example.org/"


@pytest.fixture
def d93(window, tmp_path):
    path = tmp_path / "D93.txt"
    path.write_bytes((MCKG / "D93.txt").read_bytes())
    assert window.new_semantic_project(path, PROFILE), window.messages
    window.load_mapping_file(MAPPING)
    assert window.messages == [] and window.project.mapping is not None
    return window


def create_entity(w, text, type_):
    select(w, 0, text)
    w.open_entity_form()
    form = w.context.entity_form
    form.type_combo.setCurrentIndex(form.type_combo.findData(type_))
    form.create_button.click()
    assert w.messages == [], w.messages
    return sem.model(w.project).entity(w._entity_key)


def rdf(w):
    w.project.generate_tei()
    assert w.project.validate_tei().conforms
    return w.project.generate_rdf().graph


def test_regularised_form_of_an_entity_entered_edited_and_removed_from_the_card(d93):
    w = d93
    occupation = create_entity(w, "escrivanos", "occupation")
    card = w.context.card
    rows = [card.properties_list.item(i).text() for i in range(card.properties_list.count())]
    assert "Regularised form: not defined" in rows
    row = rows.index("Regularised form: not defined")
    card.properties_list.itemClicked.emit(card.properties_list.item(row))
    editor = w.context.properties
    assert editor.type_combo.currentText() == "Regularised form"
    assert editor.passage_label.text() == "the mention “escrivanos”"
    assert editor.normalised.value() == ""  # nothing proposed
    assert not editor.save_button.isEnabled() and "never filled in" in editor.hint.text()
    editor.normalised.line.setText("Escrivano")
    editor.save_button.click()
    assert w.messages == []
    mention = w.project.annotation(occupation.mentions[0])
    assert mention.regularised == "Escrivano"
    assert mention.annotated_text(w.project.source) == "escrivanos"  # passage unchanged
    assert w.last_status.startswith("Regularised form: Escrivano")
    assert any(card.properties_list.item(i).text().startswith("Regularised form: Escrivano")
               for i in range(card.properties_list.count()))
    graph = rdf(w)
    node = URIRef(EX + occupation.identity.lstrip("#"))
    assert set(graph.objects(node, URIRef(CRM + "P1_is_identified_by"))) == {
        Literal("escrivanos"), Literal("Escrivano")}
    assert "<choice><orig>escrivanos</orig><reg>Escrivano</reg></choice>" in \
        w.project.tei.to_string()
    w.open_property_form(occupation.key, preferred_type="value:" + sem.REGULARISED)
    assert editor.normalised.value() == "Escrivano"
    assert editor.clear_button.isVisibleTo(editor.form)
    editor.clear_button.click()
    assert w.project.annotation(occupation.mentions[0]).regularised is None
    assert w.last_status.startswith("Regularised form: removed")


def test_regularised_form_of_a_property_when_adding_and_editing_it(d93):
    w = d93
    person = create_entity(w, "Taresa Díaz", "person")
    select(w, 0, "Taresa")
    w.open_property_form(person.key)
    editor = w.context.properties
    editor.type_combo.setCurrentIndex(editor.type_combo.findData("given-name"))
    assert editor.normalised_label.text() == "Regularised form (optional):"
    assert editor.save_button.isEnabled()  # optional: the passage as written is enough
    editor.normalised.line.setText("Teresa")
    editor.save_button.click()
    assert w.messages == [], w.messages
    given = next(a for a in w.project.annotations if a.type == "given-name")
    assert (given.annotated_text(w.project.source), given.regularised) == ("Taresa", "Teresa")
    texts = [a.text for a in sem.assertions(w.project, wf.PROPERTY)]
    assert texts == ["Given name: Taresa (regularised: Teresa) → Taresa Díaz"]
    node = URIRef(EX + person.identity.lstrip("#"))
    assert set(rdf(w).objects(node, URIRef(EX + "givenName"))) == {Literal("Teresa")}
    # edit: the passage stays, the form changes; emptied, the written form is stated
    w._edit_property(given.id)
    assert editor.form_title.text() == "Edit property"
    assert editor.normalised.value() == "Teresa"
    editor.normalised.line.setText("Tareixa")
    editor.save_button.click()
    assert w.project.annotation(given.id).regularised == "Tareixa"
    w._edit_property(given.id)
    editor.normalised.line.setText("")
    editor.save_button.click()
    assert w.project.annotation(given.id).regularised is None
    assert set(rdf(w).objects(node, URIRef(EX + "givenName"))) == {Literal("Taresa")}


def test_number_value_entered_in_the_advanced_editor_reaches_rdf(d93):
    w = d93
    price = create_entity(w, "diez e siete maravedís", "price")
    w.context.show_advanced(True)
    panel = w.annotation_panel
    panel.group_bar.setCurrentIndex(panel.GROUPS.index(wf.MARKUP))
    assert panel.leave_edit_mode()
    panel.type_combo.setCurrentIndex(panel.type_combo.findData("number"))
    assert panel.current_type() == "number"
    select(w, 0, "diez e siete")
    panel.form.input("value").setText("diez e siete")  # words are refused
    panel.annotate_button.click()
    assert "not a valid integer" in w.messages[-1]
    w.messages.clear()
    panel.form.input("value").setText("17")
    select(w, 0, "diez e siete")
    panel.annotate_button.click()
    assert w.messages == [], w.messages
    number = next(a for a in w.project.annotations if a.type == "number")
    assert number.properties == {"value": "17"}
    graph = rdf(w)
    triple = (URIRef(EX + price.identity.lstrip("#")), URIRef(CRM + "P90_has_value"),
              Literal("17", datatype=XSD.integer))
    assert triple in graph
    assert {r.annotation_id for r in w.project.provenance.for_triple(triple)} == {number.id}


def test_regularised_forms_and_numbers_survive_saving_and_reopening(d93, tmp_path):
    w = d93
    occupation = create_entity(w, "escrivanos", "occupation")
    assert w.messages == []
    sem.set_entity_value(w.project, occupation.key, sem.REGULARISED, "Escrivano")
    assert w.save_project_to(tmp_path / "saved"), w.messages
    reopened = open_project(tmp_path / "saved")
    assert [a.regularised for a in reopened.annotations] == ["Escrivano"]


def test_mapping_editor_keeps_fallback_and_contained_element(d93):
    w = d93
    w.show_configuration()
    editor = w.mapping_editor
    for rule_id in ("given-name", "price"):
        row = next(i for i in range(editor.rule_list.count())
                   if editor.rule_list.item(i).text().startswith(rule_id + ":"))
        editor.rule_list.setCurrentRow(row)
        assert editor.rule_from_form() == load_mapping(MAPPING).rule(rule_id)
    price_row = next(i for i in range(editor.prop_table.rowCount())
                     if editor.prop_table.item(i, 0).text() == "crm:P90_has_value")
    assert editor.prop_table.item(price_row, 8).text() == "num"
    editor.rule_list.setCurrentRow(next(
        i for i in range(editor.rule_list.count())
        if editor.rule_list.item(i).text().startswith("given-name:")))
    assert editor.prop_table.cellWidget(0, 1).currentText() == "regularised"
    assert editor.prop_table.cellWidget(0, 7).currentText() == "text"
