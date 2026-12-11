"""Controlled TEI profile customisation.

An expert duplicates the built-in profile in the GUI profile editor, defines
project-specific annotation types (Correspondent → persName, Location →
placeName, Letter date → date) with the supported attributes, and exports
the profile as a package. In a fresh session, a researcher imports the
package, annotates a letter with the custom labels, generates and validates
TEI against the profile's Relax NG schema, maps it to RDF, validates SHACL,
and saves/reopens the project. No JSON or XML is edited by hand.

Mentions are only mentions: nothing here asserts sender, addressee or any
other correspondence role.
"""

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402
from rdflib import RDF, Literal, URIRef  # noqa: E402

from semquill.domain.annotation import Target  # noqa: E402
from semquill.domain.artifacts import Artifact, ArtifactState  # noqa: E402
from semquill.gui.main_window import MainWindow  # noqa: E402

EXAMPLE = Path(__file__).parents[2] / "tests" / "fixtures" / "legacy-correspondence-profile"
PACKAGE = EXAMPLE / "historical-correspondence.zip"
SCHEMA = "https://schema.org/"
BASE = "https://example.org/letters/"

PROFILE = {
    "id": "historical-correspondence",
    "label": "Historical correspondence",
    "description": "Inline annotation profile for people, places and dates in historical letters",
}
TYPES = (  # label, element, description, (attribute, required)
    ("Correspondent", "persName", "Name of a person appearing in the letter", ("ref", False)),
    ("Location", "placeName", "Place mentioned in the letter", ("ref", False)),
    ("Letter date", "date", "Date expression in the letter", ("when", False)),
)
MENTIONS = (  # block index, text, label, properties
    (1, "Clara", "Correspondent", {"ref": "#clara"}),
    (2, "Antonio Ruiz", "Correspondent", {"ref": "#antonio-ruiz"}),
    (2, "Toledo", "Location", {"ref": "#toledo"}),
    (0, "12 de marzo de 1902", "Letter date", {"when": "1902-03-12"}),
)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def window():
    return MainWindow(interactive=False)


def shot(widget, name):
    """Set SEMQUILL_DEMO_SCREENSHOTS=<dir> to save screenshots of key steps."""
    directory = os.environ.get("SEMQUILL_DEMO_SCREENSHOTS")
    if directory:
        widget.show()
        QApplication.processEvents()
        widget.grab().save(str(Path(directory) / f"{name}.png"))


def build_profile_in_editor(w: MainWindow):
    """The expert's steps in the profile editor (forms only)."""
    editor = w.profile_editor()
    editor.id_edit.setText(PROFILE["id"])
    editor.label_edit.setText(PROFILE["label"])
    editor.description_edit.setText(PROFILE["description"])
    editor.version_edit.setText("1")
    while editor.rules:  # the built-in types are replaced by project-specific ones
        editor.types.setCurrentRow(0)
        assert editor.remove_type()
    for label, element, description, (attribute, required) in TYPES:
        editor.add_type(label, element)
        editor.type_description_edit.setText(description)
        editor._commit()
        editor.set_attribute(attribute, True, required)
    assert editor.check() == []
    return editor


def copy_letter(tmp_path) -> Path:
    path = tmp_path / "letter.txt"
    path.write_bytes((EXAMPLE / "letter.txt").read_bytes())
    return path


def annotate(w: MainWindow, block: int, text: str, label: str, properties: dict):
    """Select ``text`` in the source view and annotate it via the panel."""
    b = w.project.source.blocks[block]
    start = b.text.index(text)
    target = Target(b.id, start, start + len(text))
    w.source_view.select_target(target)
    panel = w.annotation_panel
    panel.table.clearSelection()
    index = next(i for i in range(panel.type_combo.count())
                 if panel.type_combo.itemText(i).startswith(f"{label} <"))
    panel.type_combo.setCurrentIndex(index)
    for name, value in properties.items():
        panel.form.input(name).setText(value)
    panel.annotate_button.click()
    return next(a for a in w.project.annotations if a.target == target)


def test_expert_profile_used_by_researcher(qapp, tmp_path):
    # --- expert: create the profile through the GUI and export it -------------------
    (tmp_path / "expert").mkdir()
    expert = window()
    expert.new_project_from_txt(copy_letter(tmp_path / "expert"))
    editor = build_profile_in_editor(expert)
    editor.select_type("correspondent")
    shot(editor, "profile-customisation-01-profile-editor")
    exported = tmp_path / "historical-correspondence.zip"
    assert editor.export_to(exported)
    # the example package in the repository is exactly what the GUI exports
    assert exported.read_bytes() == PACKAGE.read_bytes()
    expert.dirty = False
    expert.close()

    # --- researcher: fresh session, import the package -------------------------------
    letter = copy_letter(tmp_path)
    raw = letter.read_bytes()
    w = window()
    w.new_project_from_txt(letter)
    assert w.import_profile_package(exported), w.messages
    assert w.project.profile.id == "historical-correspondence"
    assert "Annotation profile: <b>Historical correspondence</b>" in \
        w.annotation_panel.profile_label.text()
    combo = w.annotation_panel.type_combo
    assert [combo.itemText(i) for i in range(combo.count())] == [
        "Correspondent <persName>", "Location <placeName>", "Letter date <date>"]

    anns = [annotate(w, *m) for m in MENTIONS]
    assert [a.type for a in anns] == ["correspondent", "correspondent", "location",
                                      "letter-date"]

    # --- TEI + Relax NG ----------------------------------------------------------------
    w.generate_tei()
    tei = w.tei_view.toPlainText()
    for a, (_, text, _, props) in zip(anns, MENTIONS):
        element = w.project.profile.rule_for_type(a.type).element
        attrs = "".join(f' {k}="{v}"' for k, v in props.items())
        assert f'<{element} xml:id="{a.id}"{attrs}>{text}</{element}>' in tei
    w.validate_tei()
    assert w.project.tei_report.conforms
    assert "TEI validation passed" in w.validation_panel.summary_title.text()
    w.annotation_panel.select(anns[0].id)
    w.tabs.setCurrentWidget(w.tei_view)
    shot(w, "profile-customisation-02-researcher-tei")

    # --- RDF + SHACL ---------------------------------------------------------------------
    w.load_mapping_file(EXAMPLE / "mapping.json")
    w.generate_rdf()
    g = w.project.rdf
    clara, ruiz, toledo = (URIRef(BASE + x) for x in ("clara", "antonio-ruiz", "toledo"))
    schema = lambda local: URIRef(SCHEMA + local)  # noqa: E731
    expected = {
        (clara, RDF.type, schema("Person")), (clara, schema("name"), Literal("Clara")),
        (ruiz, RDF.type, schema("Person")), (ruiz, schema("name"), Literal("Antonio Ruiz")),
        (toledo, RDF.type, schema("Place")), (toledo, schema("name"), Literal("Toledo")),
    }
    assert set(g) == expected  # nothing else: no roles, no dates invented
    w.load_shapes_file(EXAMPLE / "shapes.ttl")
    w.validate_shacl()
    assert w.project.shacl_report.conforms and w.messages == []
    w.tabs.setCurrentWidget(w.rdf_view)
    shot(w, "profile-customisation-03-researcher-rdf")

    # provenance still leads back to the original letter
    (record,) = w.project.provenance.for_resource(clara)
    assert record.annotation_id == anns[0].id
    origin = w.project.origin(_trace(record))
    assert origin.passage == "Clara" and origin.annotation_label == "Correspondent"

    # --- save and reopen ------------------------------------------------------------------
    assert w.save_project_to(tmp_path / "project")
    w.dirty = False
    w.close()
    w2 = window()
    w2.open_project_dir(tmp_path / "project")
    p2 = w2.project
    assert (p2.profile.id, p2.profile.label, p2.profile.description) == (
        PROFILE["id"], PROFILE["label"], PROFILE["description"])
    assert [r.display_label for r in p2.profile.rules] == [t[0] for t in TYPES]
    key = lambda a: (a.id, a.target, a.type, sorted(a.properties.items()))  # noqa: E731
    assert sorted(map(key, p2.annotations)) == sorted(map(key, anns))
    for step in (w2.generate_tei, w2.validate_tei, w2.generate_rdf, w2.validate_shacl):
        step()
    assert p2.tei_report.conforms and p2.shacl_report.conforms
    assert p2.state(Artifact.SHACL_VALIDATION) is ArtifactState.CURRENT
    assert letter.read_bytes() == raw
    w2.dirty = False
    w2.close()


def _trace(record):
    from semquill.validation.result import TraceTarget

    return TraceTarget("annotation", record.annotation_id, record.tei_node_id,
                       record.source_target, record.mapping_rule_id, "resource")
