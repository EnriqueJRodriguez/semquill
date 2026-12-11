"""AnnotationPanel: profile-driven property form and request signals."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QLineEdit

from semquill.domain.annotation import AnnotationSet, Target
from semquill.domain.profile import AttributeSpec, ProfileRule, TEIProfile
from semquill.gui.annotation_panel import AnnotationPanel
from semquill.profiles.loader import builtin_profile

CUSTOM = TEIProfile("custom", "1", builtin_profile().schema_path, (
    ProfileRule("role", "role", "rs", "Role", (
        AttributeSpec("type", required=True, values=("sender", "recipient")),
        AttributeSpec("key"),
        AttributeSpec("cert", values=("high", "low")),
    )),
    ProfileRule("bare", "bare", "seg", "Segment"),
))


@pytest.fixture
def panel(qapp):
    p = AnnotationPanel()
    p.set_profile(builtin_profile())
    return p


def capture(signal):
    calls = []
    signal.connect(lambda *args: calls.append(args))
    return calls


def test_form_follows_profile_rule_attributes(qapp):
    p = AnnotationPanel()
    p.set_profile(CUSTOM)
    assert [p.type_combo.itemData(i) for i in range(p.type_combo.count())] == ["role", "bare"]
    assert isinstance(p.form.input("type"), QComboBox)  # closed value list
    assert isinstance(p.form.input("key"), QLineEdit)
    assert [p.form.input("cert").itemText(i) for i in range(3)] == ["", "high", "low"]
    p.form.input("type").setCurrentText("sender")
    p.form.input("key").setText("  #ada ")
    assert p.form.values() == {"type": "sender", "key": "#ada"}  # blanks omitted, trimmed
    p.type_combo.setCurrentIndex(1)
    assert p.form.values() == {} and p.form.rule.id == "bare"


def test_builtin_person_form_is_generic(panel):
    assert panel.form.rule.id == "person"
    assert set(panel.form._inputs) == {"ref", "when"}  # from the profile, not hard-coded


def test_create_request_uses_form_values(panel):
    calls = capture(panel.create_requested)
    panel.form.input("ref").setText("#lorca")
    panel.annotate_button.click()
    assert calls == [("person", {"ref": "#lorca"})]


def test_list_select_modify_delete(panel, source):
    anns = AnnotationSet(source, builtin_profile())
    a = anns.create(Target("b1", 0, 12), "person", {"ref": "#ada"})
    b = anns.create(Target("b2", 0, 6), "place")
    selected = capture(panel.annotation_selected)
    modified = capture(panel.modify_requested)
    deleted = capture(panel.delete_requested)

    panel.set_annotations(list(anns), source)
    assert panel.table.rowCount() == 2
    assert panel.table.item(0, 1).text() == "Ada Lovelace"
    assert not panel.apply_button.isEnabled()

    panel.select(a.id)
    assert selected[-1] == (a.id,)
    panel.show_annotation(a)
    assert panel.form.input("ref").text() == "#ada"
    panel.form.input("when").setText("1815")
    panel.apply_button.click()
    assert modified == [(a.id, {"ref": "#ada", "when": "1815"})]

    panel.select(b.id)
    panel.delete_button.click()
    assert deleted == [(b.id,)]


def test_selection_survives_refresh(panel, source):
    anns = AnnotationSet(source, builtin_profile())
    a = anns.create(Target("b1", 0, 12), "person")
    panel.set_annotations(list(anns), source)
    panel.select(a.id)
    panel.set_annotations(list(anns), source)
    assert panel.selected_id() == a.id
    panel.set_annotations([], source)
    assert panel.selected_id() is None


def test_fields_have_readable_labels_with_tei_names(panel):
    panel.type_combo.setCurrentIndex(panel.type_combo.findData("person"))
    ref, when = panel.form.label("ref"), panel.form.label("when")
    assert "Entity reference" in ref.text() and "TEI: @ref" in ref.text()
    assert "Associated date" in when.text() and "TEI: @when" in when.text()
    assert "entity mentioned" in ref.toolTip()
    assert "date associated" in when.toolTip() and "birth" not in when.toolTip().lower()
    assert ref.buddy() is panel.form.input("ref")
    assert panel.form.input("when").accessibleName() == "Associated date"


def test_unknown_attributes_fall_back_to_tei_name(qapp):
    p = AnnotationPanel()
    p.set_profile(CUSTOM)  # attributes without descriptive metadata
    label = p.form.label("key")
    assert label.text() == "TEI attribute: @key"
    assert "@key" in label.toolTip()
    assert p.form.label("type").text() == "TEI attribute: @type *"


def test_field_highlight_uses_text_and_icon_and_clears(qapp):
    p = AnnotationPanel()
    p.set_profile(builtin_profile())
    p.type_combo.setCurrentIndex(p.type_combo.findData("person"))
    assert not p.highlight_field("nonexistent", "x")  # no invented field
    assert p.form.highlighted is None
    assert p.highlight_field("when", "The mapping reads this attribute.")
    marker = p.form.marker("when")
    assert p.form.highlighted == "when"
    assert not marker.isHidden() and marker.text().startswith("⚠ ")
    assert "mapping reads" in marker.text()
    assert p.form.input("when").styleSheet()
    assert "Repair candidate" in p.form.input("when").accessibleDescription()
    assert p.form.marker("ref").isHidden() and not p.form.input("ref").styleSheet()
    p.form.clear_highlight()
    assert p.form.highlighted is None and marker.isHidden()


def choose(panel, annotation_type):
    panel.type_combo.setCurrentIndex(panel.type_combo.findData(annotation_type))


def test_active_profile_is_identified(panel):
    text = panel.profile_label.text()
    profile = builtin_profile()
    assert f"Annotation profile: <b>{profile.label}</b>" in text
    assert f"{profile.id}, version {profile.version}" in text
    assert "not the whole TEI standard" in text
    assert "defines which annotation types and attributes" in panel.profile_label.toolTip()


def test_profile_without_label_shows_its_id(qapp):
    p = AnnotationPanel()
    p.set_profile(CUSTOM)  # label ""
    assert "Annotation profile: <b>custom</b>" in p.profile_label.text()


def test_annotation_types_are_explained(panel):
    combo = panel.type_combo
    assert [combo.itemText(i) for i in range(combo.count())] == [
        "Personal name <persName>", "Place name <placeName>",
        "Organisation name <orgName>", "Date <date>"]
    tip = combo.itemData(0, Qt.ItemDataRole.ToolTipRole)
    assert "person's name occurring in the source text" in tip
    choose(panel, "place")
    assert "place name occurring in the source text" in panel.type_description.text()
    assert "from the active profile" in panel.type_description.text()
    assert combo.accessibleDescription().startswith("Marks a place name")


def test_custom_types_use_their_own_or_a_generic_description(qapp):
    described = TEIProfile("c", "1", builtin_profile().schema_path, (
        ProfileRule("role", "role", "rs", "Role", description="Marks a role in a letter."),
        ProfileRule("bare", "bare", "seg", "Segment"),
    ))
    p = AnnotationPanel()
    p.set_profile(described)
    assert "Marks a role in a letter." in p.type_description.text()
    choose(p, "bare")
    text = p.type_description.text()
    assert "defined by the active profile" in text and "&lt;seg&gt;" in text


def test_tei_meaning_and_mapping_usage_are_separate(panel):
    from semquill.mapping.serialization import load_mapping

    from .conftest import DATA

    choose(panel, "person")
    when = panel.form
    assert when.usage_label("when").isHidden()  # no mapping: no usage claimed
    assert "birth" not in when.input("when").toolTip().lower()

    panel.set_mapping(load_mapping(DATA / "birth_date_mapping.json"))
    usage = when.usage_label("when").text()
    assert "Active mapping: generates schema:birthDate as a xsd:gYear value" in usage
    assert "rule “person”" in usage
    assert "identifies the generated RDF resource" in when.usage_label("ref").text()
    tip = when.input("when").toolTip()
    assert tip.startswith("TEI meaning (TEI: @when on <persName>): A date associated")
    assert "\nActive mapping: generates schema:birthDate" in tip

    choose(panel, "date")  # no rule for <date> in this mapping
    assert panel.form.usage_label("when").text() == "<small>Active mapping: not used.</small>"


def test_mapping_update_keeps_the_repair_highlight(panel):
    from semquill.mapping.serialization import load_mapping

    from .conftest import DATA

    choose(panel, "person")
    panel.highlight_field("when", "Repair candidate: x")
    panel.set_mapping(load_mapping(DATA / "birth_date_mapping.json"))
    assert panel.form.highlighted == "when"
    assert "Repair candidate" in panel.form.input("when").accessibleDescription()
    panel.form.clear_highlight()
    assert panel.form.input("when").accessibleDescription().startswith("TEI meaning")
