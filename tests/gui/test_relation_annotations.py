"""Relations between annotations through the GUI: creating, inspecting, editing, removing and persisting a relation
between annotations in the main window, on the D77 project.

The vertical slice: text → relation annotation (link editor) → TEI → mapping → RDF triple
→ strict SHACL, then repair of a removed link through the GUI. The project is copied
first; nothing in the repository changes.
"""

import shutil
from pathlib import Path

from rdflib import URIRef

from semquill.gui.annotation_panel import LinkEditor
from semquill.project.persistence import open_project

from .conftest import select

ROOT = Path(__file__).parents[2]
CASE = ROOT / "tests" / "fixtures" / "mckg" / "linked-d77"
EX = "http://example.org/"
P23 = URIRef("http://www.cidoc-crm.org/cidoc-crm/P23_transferred_title_from")
SELLER = (URIRef(EX + "D77"), P23, URIRef(EX + "D77P224"))
CLAUSE = ("yo Mayor Ferrándiz, morador en Borondes que ye en Grado, filla de Iohan Pérez e de "
          "Mayor Ferrándiz, que Dios perdone, viendo")


def _pipeline(window):
    window.generate_tei()
    window.validate_tei()
    window.generate_rdf()
    window.validate_shacl()
    return window.project


def _p18(project):
    return [r for r in project.shacl_report.results
            if str(r.source_shape).endswith("/Purchase-P18")]


def _open(window, tmp_path):
    project_dir = tmp_path / "project"
    shutil.copytree(CASE / "project", project_dir)
    window.open_project_dir(project_dir)
    return project_dir


def _seller(project):
    return next(a for a in project.annotations if a.type == "seller")


def test_relation_created_inspected_edited_removed_and_saved_in_the_gui(window, tmp_path):
    project_dir = _open(window, tmp_path)
    p = window.project
    seller = _seller(p)
    target = seller.properties["corresp"][1:]
    panel = window.annotation_panel

    # inspect: the relation annotation shows its link by the target's text, not an id
    assert panel.select(seller.id)
    editor = panel.form.input("corresp")
    assert isinstance(editor, LinkEditor)
    assert editor.ids() == [target]
    assert editor.links.item(0).text() == "→ “Mayor Ferrándiz” — Person"
    row = panel._ids.index(seller.id)
    assert "corresp=→“Mayor Ferrándiz”" in panel.table.item(row, 2).text()

    # delete it, then create it again from the text with the link editor
    panel.delete_button.click()
    assert all(a.type != "seller" for a in window.project.annotations)
    assert _p18(_pipeline(window))
    select(window, 0, CLAUSE)
    panel.leave_edit_mode("seller")
    panel.form.input("ref").setText("#D77")
    editor = panel.form.input("corresp")
    editor.choice.setCurrentIndex(editor.choice.findData(target))
    editor.add_button.click()
    panel.annotate_button.click()
    assert window.messages == []
    created = _seller(window.project)
    assert created.properties == {"ref": "#D77", "corresp": f"#{target}"}
    p = _pipeline(window)
    assert p.tei_report.conforms and SELLER in p.rdf and not _p18(p)
    (rec,) = p.provenance.for_triple(SELLER)
    assert (rec.annotation_id, rec.target_annotation_id) == (created.id, target)

    # modify: remove the link and apply -> the triple disappears, SHACL reports it
    assert panel.select(created.id)
    editor = panel.form.input("corresp")
    editor.links.setCurrentRow(0)
    editor.remove_button.click()
    panel.apply_button.click()
    p = _pipeline(window)
    assert SELLER not in p.rdf
    (result,) = _p18(p)
    guidance = p.diagnose(result).repair
    assert guidance.unique.annotation_id == created.id and guidance.unique.attribute == "corresp"

    # repair through the GUI: add the link again
    assert panel.select(created.id)
    editor = panel.form.input("corresp")
    editor.choice.setCurrentIndex(editor.choice.findData(target))
    editor.add_button.click()
    panel.apply_button.click()
    p = _pipeline(window)
    assert SELLER in p.rdf and not _p18(p)

    # persistence and TEI export
    window.save_project_to(project_dir)
    reopened = open_project(project_dir)
    assert reopened.annotation(created.id).properties["corresp"] == f"#{target}"
    tei = tmp_path / "d77.xml"
    window.export_tei_to(tei)
    assert f'corresp="#{target}"' in tei.read_text(encoding="utf-8")


def test_dangling_link_is_shown_and_reported(window, tmp_path):
    _open(window, tmp_path)
    p = window.project
    seller = _seller(p)
    target = seller.properties["corresp"][1:]
    window.annotation_panel.select(target)
    window.annotation_panel.delete_button.click()  # deleting the target leaves a dangling link
    window.annotation_panel.select(seller.id)
    editor = window.annotation_panel.form.input("corresp")
    assert editor.links.item(0).text().startswith("⚠ #")
    window.generate_tei()
    window.validate_tei()
    report = window.project.tei_report
    assert not report.conforms
    assert [r.constraint for r in report.results] == ["pointer"]


def test_previous_projects_without_links_still_open_and_run(window, tmp_path):
    project_dir = tmp_path / "typed-d77"
    shutil.copytree(ROOT / "tests" / "fixtures" / "mckg" / "typed-d77" / "project", project_dir)
    window.open_project_dir(project_dir)
    p = _pipeline(window)
    assert p.tei_report.conforms and len(p.rdf) == 89
