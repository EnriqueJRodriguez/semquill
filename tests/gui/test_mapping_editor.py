"""MappingEditor: forms <-> immutable domain SemanticMapping."""

import pytest
from PySide6.QtCore import QCoreApplication, QEvent

from semquill.domain.mapping import (
    MappingError,
    MappingRule,
    PropertyRule,
    SemanticMapping,
    SubjectRule,
)
from semquill.gui.mapping_editor import MappingEditor
from semquill.mapping.serialization import load_mapping

from .conftest import DATA


@pytest.fixture
def editor(qapp):
    e = MappingEditor()
    yield e
    # The editor has no parent and its signal lambdas form reference cycles: left to the
    # garbage collector it is destroyed at interpreter exit, after the QApplication, and
    # Qt aborts (access violation; exit code 127/139). Destroy it while the app exists.
    e.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_round_trips_existing_mappings(editor):
    for name in ("mapping_a.json", "mapping_b.json", "birth_date_mapping.json"):
        mapping = load_mapping(DATA / name)
        editor.set_mapping(mapping)
        assert editor.to_mapping() == mapping


def test_form_builds_expected_mapping(editor):
    editor.set_mapping(None)
    editor.id_edit.setText("gui-mapping")
    editor.version_edit.setText("2")
    editor.base_edit.setText("https://example.org/id/")
    editor._add_ns_row("schema", "https://schema.org/")
    editor._add_ns_row("xsd", "http://www.w3.org/2001/XMLSchema#")
    editor.new_rule()
    editor.rule_id_edit.setText("person")
    editor.element_combo.setCurrentText("persName")
    editor.subject_source.setCurrentText("attribute")
    editor.subject_attribute.setText("ref")
    editor.types_edit.setText("schema:Person")
    editor._add_prop_row(PropertyRule("schema:name", "text"))
    editor._add_prop_row(PropertyRule("schema:birthDate", "attribute", "when", datatype="xsd:gYear"))

    mapping = editor.to_mapping()
    assert isinstance(mapping, SemanticMapping)
    assert mapping == SemanticMapping(
        "gui-mapping", "2",
        {"schema": "https://schema.org/", "xsd": "http://www.w3.org/2001/XMLSchema#"},
        (MappingRule("person", "persName", SubjectRule("attribute", "ref"), ("schema:Person",), (
            PropertyRule("schema:name", "text"),
            PropertyRule("schema:birthDate", "attribute", "when", "literal", "xsd:gYear"),
        )),),
        "https://example.org/id/",
    )


def test_constant_values_round_trip_through_the_form(editor):
    mapping = SemanticMapping(
        "m", "1", {"ex": "http://example.org/"},
        (MappingRule("sale", "rs", SubjectRule("attribute", "ref"), ("ex:Sale",), (
            PropertyRule("ex:hasType", "constant", term="iri", value="ex:SaleType"),
            PropertyRule("ex:label", "constant", value="Sale"),
            PropertyRule("ex:name", "text"),
        )),),
        "http://example.org/",
    )
    editor.set_mapping(mapping)
    assert editor.prop_table.item(0, 2).text() == "ex:SaleType"
    assert editor.to_mapping() == mapping
    editor.prop_table.item(1, 2).setText("")  # an empty constant is rejected by the domain
    with pytest.raises(MappingError):
        editor.rule_from_form()


def test_reference_properties_round_trip_through_the_form(editor):
    mapping = SemanticMapping(
        "m", "1", {"ex": "http://example.org/"},
        (MappingRule("father", "rs", SubjectRule("attribute", "ref"), (), (
            PropertyRule("ex:father", "reference", "corresp", "iri", targets=("persName",)),
            PropertyRule("ex:child", "reference", "corresp", "iri", inverse=True),
        )),),
        "http://example.org/",
    )
    editor.set_mapping(mapping)
    assert editor.prop_table.cellWidget(1, 5).currentText() == "yes"
    assert editor.prop_table.item(0, 6).text() == "persName"
    assert editor.to_mapping() == mapping
    editor.prop_table.cellWidget(0, 3).setCurrentText("literal")  # a reference yields an IRI
    with pytest.raises(MappingError):
        editor.rule_from_form()


def test_mapping_a_to_b_by_editing_type(editor):
    a = load_mapping(DATA / "mapping_a.json")
    editor.set_mapping(a)
    editor._add_ns_row("crm", "http://www.cidoc-crm.org/cidoc-crm/")
    editor.types_edit.setText("crm:E21_Person")
    b = editor.to_mapping()
    assert b.rule("person").types == ("crm:E21_Person",)
    assert b.rule("person").properties == a.rule("person").properties


def test_domain_rejects_invalid_forms(editor):
    editor.set_mapping(load_mapping(DATA / "mapping_a.json"))
    editor.types_edit.setText("foaf:Person")  # undeclared prefix
    with pytest.raises(MappingError):
        editor.to_mapping()
    errors = []
    editor.error.connect(errors.append)
    applied = []
    editor.apply_requested.connect(applied.append)
    editor.apply_button.click()
    assert applied == [] and "foaf" in errors[0]


def test_rule_switch_requires_valid_rule(editor):
    editor.set_mapping(load_mapping(DATA / "birth_date_mapping.json"))
    errors = []
    editor.error.connect(errors.append)
    editor.rule_id_edit.setText("")  # invalid
    editor.rule_list.setCurrentRow(1)
    assert errors and editor.rule_list.currentRow() == 0


def test_new_and_delete_rules(editor):
    editor.set_mapping(load_mapping(DATA / "birth_date_mapping.json"))
    editor.rule_list.setCurrentRow(1)
    editor.delete_rule()
    assert [r.id for r in editor.to_mapping().rules] == ["person"]
    editor.new_rule()
    editor.types_edit.setText("schema:Thing")
    editor.element_combo.setCurrentText("orgName")
    editor.subject_source.setCurrentText("xml_id")
    mapping = editor.to_mapping()
    assert [r.id for r in mapping.rules] == ["person", "rule2"]
    assert mapping.rule("rule2").subject == SubjectRule("xml_id")
    assert not editor.subject_attribute.isEnabled()


def test_apply_emits_domain_mapping(editor):
    mapping = load_mapping(DATA / "mapping_b.json")
    editor.set_mapping(mapping)
    applied = []
    editor.apply_requested.connect(applied.append)
    editor.apply_button.click()
    assert applied == [mapping]
