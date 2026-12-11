"""Typed TEI references and attribute-aware RDF mapping.

An expert creates, in the GUI profile editor, two annotation categories that
share one TEI element: *Person mention* → <rs type="person"> and *Place
mention* → <rs type="place">, with @type fixed by the profile and @ref
entered by researchers. The profile is exported; in a fresh session a
researcher imports it and annotates a letter without ever typing @type. Two
mapping rules select the same element by exact @type
(rs[@type="person"] → schema:Person, rs[@type="place"] → schema:Place).
The scenario checks the typed TEI (Relax NG), the exact RDF graph (four
triples), SHACL conformance and the provenance of each resource.

No correspondence role, relationship or location of anyone is inferred.
"""

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402
from rdflib import RDF, Literal, URIRef  # noqa: E402

from semquill.domain.annotation import Target  # noqa: E402
from semquill.gui.main_window import MainWindow  # noqa: E402
from semquill.profiles.capabilities import TYPED_CATALOGUE  # noqa: E402
from semquill.validation.result import TraceTarget  # noqa: E402

EXAMPLE = Path(__file__).parents[2] / "tests" / "fixtures" / "typed-references"
PACKAGE = EXAMPLE / "typed-references.zip"
BASE = "https://example.org/typed-letters/"
SCHEMA = "https://schema.org/"
PROFILE = {
    "id": "typed-references",
    "label": "Typed references in letters",
    "description": "Person and place mentions encoded as TEI <rs> with a fixed @type",
}
TYPES = (  # label, identifier, fixed @type, description
    ("Person mention", "person-mention", "person", "A person named or referred to in the text"),
    ("Place mention", "place-mention", "place", "A place named or referred to in the text"),
)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def window():
    return MainWindow(interactive=False)


def build_profile_in_editor(w: MainWindow):
    """The expert's steps, through the editor's widgets and buttons."""
    editor = w.profile_editor()
    editor.id_edit.setText(PROFILE["id"])
    editor.label_edit.setText(PROFILE["label"])
    editor.description_edit.setText(PROFILE["description"])
    editor.version_edit.setText("1")
    assert editor.select_schema(TYPED_CATALOGUE)  # <rs> needs the typed-reference schema
    while editor.rules:
        editor.types.setCurrentRow(0)
        editor.remove_button.click()
    for label, type_id, fixed, description in TYPES:
        editor.add_button.click()  # the real button
        editor.type_label_edit.setText(label)
        editor.type_description_edit.setText(description)
        editor.type_id_edit.setText(type_id)
        editor._commit()
        editor.element_combo.setCurrentIndex(editor.element_combo.findData("rs"))
        editor.set_attribute("type", True, fixed=fixed)
        editor.set_attribute("ref", True)
        assert f'type="{fixed}" ref="#example"' in editor.preview_view.toPlainText()
    assert editor.check() == []
    return editor


def copy_letter(directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "letter.txt"
    path.write_bytes((EXAMPLE / "letter.txt").read_bytes())
    return path


def annotate(w, text, label, ref):
    (block,) = [b for b in w.project.source.blocks if text in b.text]
    start = block.text.index(text)
    target = Target(block.id, start, start + len(text))
    w.source_view.select_target(target)
    panel = w.annotation_panel
    panel.table.clearSelection()
    panel.type_combo.setCurrentIndex(next(
        i for i in range(panel.type_combo.count())
        if panel.type_combo.itemText(i).startswith(f"{label} <")))
    fixed = panel.form.fixed_label("type").text()  # visible, not editable
    with pytest.raises(KeyError):
        panel.form.input("type")
    panel.form.input("ref").setText(ref)
    panel.annotate_button.click()
    return next(a for a in w.project.annotations if a.target == target), fixed


def test_typed_references(qapp, tmp_path):
    # --- expert ------------------------------------------------------------------------
    expert = window()
    expert.new_project_from_txt(copy_letter(tmp_path / "expert"))
    editor = build_profile_in_editor(expert)
    exported = tmp_path / "typed-references.zip"
    assert editor.export_to(exported)
    assert exported.read_bytes() == PACKAGE.read_bytes()  # the shipped package
    expert.dirty = False
    expert.close()

    # --- researcher ----------------------------------------------------------------------
    letter = copy_letter(tmp_path / "researcher")
    raw = letter.read_bytes()
    w = window()
    w.new_project_from_txt(letter)
    assert w.import_profile_package(exported), w.messages
    combo = w.annotation_panel.type_combo
    assert [combo.itemText(i) for i in range(combo.count())] == [
        "Person mention <rs>", "Place mention <rs>"]
    clara, shown = annotate(w, "Clara", "Person mention", "#clara")
    assert "@type = person" in shown
    toledo, shown = annotate(w, "Toledo", "Place mention", "#toledo")
    assert "@type = place" in shown
    assert dict(clara.properties) == {"ref": "#clara"}  # @type never entered
    assert dict(toledo.properties) == {"ref": "#toledo"}

    # --- TEI -------------------------------------------------------------------------------
    w.generate_tei()
    tei = w.tei_view.toPlainText()
    assert f'<rs xml:id="{clara.id}" type="person" ref="#clara">Clara</rs>' in tei
    assert f'<rs xml:id="{toledo.id}" type="place" ref="#toledo">Toledo</rs>' in tei
    w.validate_tei()
    assert w.project.tei_report.conforms

    # --- RDF -------------------------------------------------------------------------------
    w.load_mapping_file(EXAMPLE / "mapping.json")
    labels = [w.mapping_editor.rule_list.item(i).text()
              for i in range(w.mapping_editor.rule_list.count())]
    assert labels == ['person-reference: <rs[@type="person"]> → schema:Person',
                      'place-reference: <rs[@type="place"]> → schema:Place']
    w.generate_rdf()
    g = w.project.rdf
    c, t = URIRef(BASE + "clara"), URIRef(BASE + "toledo")
    s = lambda local: URIRef(SCHEMA + local)  # noqa: E731
    assert set(g) == {(c, RDF.type, s("Person")), (c, s("name"), Literal("Clara")),
                      (t, RDF.type, s("Place")), (t, s("name"), Literal("Toledo"))}
    assert len(g) == 4

    # --- SHACL -----------------------------------------------------------------------------
    w.load_shapes_file(EXAMPLE / "shapes.ttl")
    w.validate_shacl()
    report = w.project.shacl_report
    assert report.conforms and report.results == ()

    # --- provenance: each resource from its own passage, annotation and rule ---------------
    for resource, annotation, passage, rule, selector in (
            (c, clara, "Clara", "person-reference", 'rs[@type="person"]'),
            (t, toledo, "Toledo", "place-reference", 'rs[@type="place"]')):
        (record,) = w.project.provenance.for_resource(resource)
        assert (record.annotation_id, record.mapping_rule_id) == (annotation.id, rule)
        origin = w.project.origin(TraceTarget("annotation", record.annotation_id,
                                              record.tei_node_id, record.source_target,
                                              record.mapping_rule_id, "resource"))
        assert (origin.passage, origin.tei_element, origin.mapping_selector) == (
            passage, "rs", selector)
    # no cross-matching: the person rule never touched Toledo and vice versa
    rules_by_annotation = {r.annotation_id: r.mapping_rule_id
                           for r in w.project.provenance.resource_records()}
    assert rules_by_annotation == {clara.id: "person-reference", toledo.id: "place-reference"}

    # --- save / reopen -------------------------------------------------------------------
    assert w.save_project_to(tmp_path / "project")
    w.dirty = False
    w.close()
    w2 = window()
    w2.open_project_dir(tmp_path / "project")
    p2 = w2.project
    assert [(r.id, r.element, r.fixed_attributes) for r in p2.profile.rules] == [
        ("person-mention", "rs", {"type": "person"}), ("place-mention", "rs", {"type": "place"})]
    assert p2.mapping.rules[0].match.equals == "person"
    for step in (w2.generate_tei, w2.validate_tei, w2.generate_rdf, w2.validate_shacl):
        step()
    assert p2.tei_report.conforms and p2.shacl_report.conforms and len(p2.rdf) == 4
    assert letter.read_bytes() == raw and w2.messages == []
    w2.dirty = False
    w2.close()
