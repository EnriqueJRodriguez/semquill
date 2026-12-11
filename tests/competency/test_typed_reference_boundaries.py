"""Boundaries of typed references and attribute selectors.

Using the typed-reference fixture (tests/fixtures/typed-references): selectors never
cross-match, a missing @type matches nothing, rules without selectors keep
element-only behaviour, several matching rules are additive, and inconsistent
or unsupported configurations are rejected without partial activation.
"""

import json
import os
import zipfile
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402
from rdflib import RDF, URIRef  # noqa: E402

from semquill.domain.annotation import Target  # noqa: E402
from semquill.domain.artifacts import Artifact as A  # noqa: E402
from semquill.domain.artifacts import ArtifactState as S  # noqa: E402
from semquill.gui.main_window import MainWindow  # noqa: E402
from semquill.mapping.serialization import load_mapping, mapping_to_dict  # noqa: E402

EXAMPLE = Path(__file__).parents[2] / "tests" / "fixtures" / "typed-references"
PACKAGE = EXAMPLE / "typed-references.zip"
BASE = "https://example.org/typed-letters/"
SCHEMA = "https://schema.org/"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def w(qapp, tmp_path):
    letter = tmp_path / "letter.txt"
    letter.write_bytes((EXAMPLE / "letter.txt").read_bytes())
    window = MainWindow(interactive=False)
    window.new_project_from_txt(letter)
    assert window.import_profile_package(PACKAGE)
    for text, type_, ref in (("Clara", "person-mention", "#clara"),
                             ("Toledo", "place-mention", "#toledo")):
        (b,) = [b for b in window.project.source.blocks if text in b.text]
        start = b.text.index(text)
        window.source_view.select_target(Target(b.id, start, start + len(text)))
        window.annotate_selection(type_, {"ref": ref})
    yield window
    window.dirty = False
    window.close()


def mapping_file(tmp_path, change):
    data = json.loads((EXAMPLE / "mapping.json").read_text(encoding="utf-8"))
    change(data)
    path = tmp_path / "mapping.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def types_of(w, local):
    return set(w.project.rdf.objects(URIRef(BASE + local), RDF.type))


def run(w, mapping):
    w.load_mapping_file(mapping)
    w.generate_tei()
    w.generate_rdf()


def test_selectors_do_not_cross_match(w):
    run(w, EXAMPLE / "mapping.json")
    assert types_of(w, "clara") == {URIRef(SCHEMA + "Person")}
    assert types_of(w, "toledo") == {URIRef(SCHEMA + "Place")}
    rules = {r.annotation_id: r.mapping_rule_id
             for r in w.project.provenance.resource_records()}
    assert sorted(rules.values()) == ["person-reference", "place-reference"]


def test_selector_value_absent_from_the_document_matches_nothing(w, tmp_path):
    # a rule requiring @type="organisation" matches neither annotation
    path = mapping_file(tmp_path, lambda d: d["rules"][0]["match"].update(equals="organisation"))
    run(w, path)
    assert types_of(w, "clara") == set()
    assert w.project.provenance.for_resource(URIRef(BASE + "clara")) == ()


def test_rule_without_selector_keeps_legacy_behaviour_and_rules_add_up(w, tmp_path):
    def add_generic(d):
        generic = dict(d["rules"][0], id="any-reference", types=["schema:Thing"])
        del generic["match"]
        d["rules"].append(generic)
    run(w, mapping_file(tmp_path, add_generic))
    assert types_of(w, "clara") == {URIRef(SCHEMA + "Person"), URIRef(SCHEMA + "Thing")}
    assert types_of(w, "toledo") == {URIRef(SCHEMA + "Place"), URIRef(SCHEMA + "Thing")}
    clara_rules = {r.mapping_rule_id
                   for r in w.project.provenance.for_resource(URIRef(BASE + "clara"))}
    assert clara_rules == {"person-reference", "any-reference"}  # only rules that matched


@pytest.mark.parametrize("change, message", [
    (lambda d: d["rules"][0]["match"].update(operator="startsWith"),
     "only exact matching is supported"),
    (lambda d: d["rules"][0].update(match={"attribute": "type"}), "missing key(s) ['equals']"),
    (lambda d: d["rules"][0].update(match={"attribute": "@type", "equals": "person"}),
     "not a valid attribute name"),
])
def test_invalid_selectors_are_rejected_and_mapping_unchanged(w, tmp_path, change, message):
    w.load_mapping_file(EXAMPLE / "mapping.json")
    before = (w.project.mapping, w.project.states.as_dict())
    w.load_mapping_file(mapping_file(tmp_path, change))
    assert message in w.messages[-1]
    assert (w.project.mapping, w.project.states.as_dict()) == before


def package_variant(tmp_path, change):
    with zipfile.ZipFile(PACKAGE) as zf:
        files = {n: zf.read(n) for n in zf.namelist()}
    data = json.loads(files["profile.json"])
    change(data)
    files["profile.json"] = json.dumps(data).encode()
    path = tmp_path / "variant.zip"
    with zipfile.ZipFile(path, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return path


@pytest.mark.parametrize("change, message", [
    (lambda d: d["rules"][1].update(id="person-mention", annotation_type="person-mention"),
     "duplicate rule"),
    (lambda d: d["rules"][0].update(element="name"), "<name> is not in the catalogue"),
    (lambda d: d["rules"][0]["attributes"].update(when={"required": False}),
     "@when is not allowed on <rs>"),
    (lambda d: d["rules"][0]["attributes"]["type"].update(fixed="two words"),
     "is not a valid @type"),
    (lambda d: d["rules"][0]["attributes"]["type"].update(required=True),
     "cannot also be required"),
])
def test_inconsistent_profiles_are_rejected_without_partial_activation(w, tmp_path, change,
                                                                        message):
    before = (w.project.profile, w.project.annotations, w.project.states.as_dict())
    assert not w.import_profile_package(package_variant(tmp_path, change))
    assert message in w.messages[-1]
    assert (w.project.profile, w.project.annotations, w.project.states.as_dict()) == before


def test_profile_and_mapping_changes_invalidate_previous_verdicts(w):
    run(w, EXAMPLE / "mapping.json")
    w.validate_tei()
    w.load_shapes_file(EXAMPLE / "shapes.ttl")
    w.validate_shacl()
    assert w.project.state(A.SHACL_VALIDATION) is S.CURRENT
    w.load_mapping_file(EXAMPLE / "mapping.json")
    assert w.project.state(A.SHACL_VALIDATION) is S.STALE
    assert "NOT RUN" in w.validation_panel.shacl_label.text()
    editor = w.profile_editor()
    editor.select_type("person-mention")
    editor.type_label_edit.setText("Person referred to")
    editor._commit()
    editor.id_edit.setText("typed-references-relabelled")
    assert editor.apply() and w.apply_profile(editor.result_profile)
    assert w.project.state(A.TEI) is S.STALE and w.project.state(A.TEI_VALIDATION) is S.STALE


def test_mapping_editor_saves_selectors(w, tmp_path):
    w.load_mapping_file(EXAMPLE / "mapping.json")
    editor = w.mapping_editor
    editor.rule_list.setCurrentRow(1)
    editor.match_value.setText("location")  # unsaved form change ...
    w.save_mapping_file(tmp_path / "saved.json")  # ... is included, not ignored
    saved = load_mapping(tmp_path / "saved.json")
    assert [(r.id, r.match.attribute, r.match.equals) for r in saved.rules] == [
        ("person-reference", "type", "person"), ("place-reference", "type", "location")]
    assert mapping_to_dict(saved)["rules"][1]["match"] == {"attribute": "type",
                                                          "equals": "location"}
    editor.match_attribute.setText("")
    editor._apply()
    assert "enter the attribute to match" in w.messages[-1]
