"""Installation self-test: run the bundled examples through the real GUI.

``SemQuill.exe --self-test report.json`` (or ``python -m
semquill.gui --self-test report.json``) exercises every runtime resource
of a distribution — identity (title, icon, About dialog), Qt platform and image-format
plugins, bundled semantic profiles and Relax NG
schemas, RDFLib, pySHACL, persistence — with the ordinary semantic workflow on
``examples/d93``, ``examples/d77`` and ``examples/publications``, and writes a
JSON report. Exit code 0 means every step passed. Nothing is sent over the network.

The legacy-profile scenarios are reproduced by the test suite, not here: the
application no longer creates projects with legacy profiles.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import traceback
from pathlib import Path

from semquill import __version__
from semquill.domain.annotation import Target

DATE_TEXT = ("veynte e nueve días de mayo, era de mille e trezientos e ochaenta e seys "
             "annos")
DATE = "1348-05-29"


def example_dir() -> Path:
    """examples/ next to the executable (frozen) or in the source tree.

    A non-editable installation has no source tree around the package (the examples are
    not part of the Python package): the examples of the current directory are used,
    i.e. the self-test is run from the root of a repository checkout.
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "examples"
    source_tree = Path(__file__).resolve().parents[3] / "examples"
    if source_tree.is_dir():
        return source_tree
    return Path.cwd() / "examples"


def _menu_texts(menu) -> list[str]:
    out = []
    for action in menu.actions():
        out.append(action.text())
        if action.menu() is not None:
            out += _menu_texts(action.menu())
    return out


def run(app, report_path: Path, example: Path | None = None) -> int:
    from rdflib import Literal, URIRef
    from rdflib.namespace import RDF

    from semquill.gui.branding import NAME, app_icon
    from semquill.gui.export_view import OK, RDF_ROUTE, TEI_ROUTE
    from semquill.gui.main_window import MainWindow
    from semquill.project import semantic as sem
    from semquill.provenance.trace import traceability

    examples = example or example_dir()
    steps: list[str] = []
    report = {"version": __version__, "frozen": bool(getattr(sys, "frozen", False)),
              "platform": app.platformName(), "examples": str(examples), "steps": steps}

    def check(condition: bool, step: str) -> None:
        if not condition:
            raise AssertionError(f"{step} failed; messages: {w.messages}")
        steps.append(step)

    w = MainWindow(interactive=False)

    def select(text: str) -> None:
        block = next(b for b in w.project.source.blocks if text in b.text)
        start = block.text.index(text)
        w.source_view.select_target(Target(block.id, start, start + len(text)))

    def create_entity(text: str, type_: str):
        select(text)
        w.open_entity_form()
        form = w.context.entity_form
        form.type_combo.setCurrentIndex(form.type_combo.findData(type_))
        form.create_button.click()
        return sem.model(w.project).entity(w._entity_key)

    try:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            d93 = examples / "d93"
            # 0. identity: name, icon in every size of the Windows icon, About dialog
            about = w.show_about()
            sizes = {s.width() for s in app_icon().availableSizes()}
            check(w.windowTitle() == NAME and not w.windowIcon().isNull()
                  and {16, 24, 32, 48, 64, 128, 256} <= sizes
                  and about.logo.pixmap() is not None and not about.logo.pixmap().isNull()
                  and f"{NAME}</b> {__version__}" in about.text.text(),
                  f"identity: {NAME} {__version__} window title, icon and About dialog")
            about.deleteLater()
            # 1. start: one ordinary way to create projects
            menus = [a.text() for a in w.menuBar().actions()]
            texts = [t for a in w.menuBar().actions() if a.menu() for t in _menu_texts(a.menu())]
            check("A&dvanced" not in menus and not any("legacy" in t.lower() for t in texts)
                  and "New project…" in texts,
                  "start: New project… is the only way to create a project (no legacy option)")
            # 2. new semantic project with the MCKG v5 profile package
            shutil.copyfile(d93 / "source" / "D93.txt", tmp / "D93.txt")
            check(w.new_semantic_project(tmp / "D93.txt", d93 / "profile" / "mckg-profile.zip")
                  and w.project.profile.categorised and w.project.profile.version == "5",
                  "new semantic project, MCKG v5 profile package imported")
            # 3. entities, property, relation
            person = create_entity("Alffonso Ferrándiz", "person")
            place = create_entity("Fueio", "place")
            date = create_entity(DATE_TEXT, "date")
            check(len(sem.model(w.project).entities) == 3 and not w.messages,
                  "entities annotated from text selections")
            select("Alffonso")
            w.open_property_form(person.key)
            editor = w.context.properties
            editor.type_combo.setCurrentIndex(editor.type_combo.findData("given-name"))
            editor.save_button.click()
            w.open_relation_form(person.key, place.key)
            relations = w.context.relations
            relations.type_combo.setCurrentIndex(relations.type_combo.findData("residence"))
            relations.save_button.click()
            assertions = [a.text for kind in ("property", "relation")
                          for a in sem.assertions(w.project, kind)]
            check(any("Given name" in t for t in assertions)
                  and any("Residence" in t for t in assertions) and not w.messages,
                  "property and relation created")
            # a kinship relation, stated in one direction only (parent -> child)
            father = create_entity("Fernán Garçía", "person")
            w.open_relation_form(father.key, person.key)
            relations.type_combo.setCurrentIndex(relations.type_combo.findData("child"))
            relations.save_button.click()
            check(any("Child" in a.text for a in sem.assertions(w.project, "relation"))
                  and not w.messages, "kinship relation (Child) created")
            # 4. the normalised date, typed by hand
            w.open_property_form(date.key, preferred_type="value:when")
            editor.normalised.line.setText("1348-02-30")
            refused = not editor.save_button.isEnabled()
            editor.normalised.line.setText(DATE)
            editor.save_button.click()
            check(refused and sem.entity_values(w.project, date.key)[0].value == DATE,
                  "normalised date entered by hand (invalid date refused)")
            # 5. save and reopen
            count = len(w.project.annotations)
            check(w.save_project_to(tmp / "project") and w.open_project_dir(tmp / "project")
                  and len(w.project.annotations) == count
                  and sem.entity_values(w.project, date.key)[0].value == DATE,
                  "project saved and reopened (annotations and date kept)")
            # 6. TEI
            x = w.export_panel
            x.show_route(TEI_ROUTE)
            x.tei_button.click()
            w.export_tei_to(tmp / "d93.xml")
            check([x.tei_rows[k].level for k in ("generation", "validity", "conservation")]
                  == [OK, OK, OK] and f'when="{DATE}"' in w.project.tei.to_string()
                  and (tmp / "d93.xml").stat().st_size > 0,
                  "TEI generated, valid against the profile schema, conserving; saved")
            # 7. mapping, RDF, SHACL, traceability
            x.show_route(RDF_ROUTE)
            w.load_mapping_file(d93 / "mapping" / "mapping.json")
            check(w.project.mapping is not None and not w.messages, "RDF mapping loaded")
            w.load_shapes_file(d93 / "shapes" / "mckg-source.strict.shacl.ttl")
            x.rdf_button.click()
            crm = "http://www.cidoc-crm.org/cidoc-crm/"
            when = Literal(DATE, datatype=URIRef("http://www.w3.org/2001/XMLSchema#date"))
            rdf = w.project.rdf
            check(x.rdf_rows["generation"].level == OK and len(rdf) > 0
                  and any(o == when for _, p_, o in rdf.triples(
                      (None, URIRef(crm + "P82_at_some_time_within"), None)))
                  and (None, RDF.type, URIRef(crm + "E21_Person")) in rdf,
                  "RDF generated (the date as crm:P82_at_some_time_within xsd:date)")
            mapping = w.project.mapping
            ex = dict(mapping.namespaces)["ex"]
            parent, child = (URIRef(mapping.base + e.identity.lstrip("#"))
                             for e in (father, person))
            check((parent, URIRef(ex + "child"), child) in rdf
                  and (child, URIRef(ex + "father"), parent) not in rdf,
                  "Child relation mapped (parent ex:child child; no inverse derived)")
            check(w.project.shacl_report is not None
                  and "not run" not in x.rdf_rows["shacl"].state.text(),
                  "SHACL validation run (pySHACL)")
            t = traceability(rdf, w.project.provenance)
            check(t.complete and f"{t.total}/{t.total} triples with recorded provenance (100%)"
                  in x.rdf_rows["trace"].state.text(), "traceability indicator: 100%")
            w.export_turtle_to(tmp / "d93.ttl")
            check((tmp / "d93.ttl").stat().st_size > 0, "Turtle saved")
            # 8. the ready D77 project reproduces the documentary coverage evaluation
            shutil.copytree(examples / "d77" / "project", tmp / "d77")
            w.dirty = False
            check(w.open_project_dir(tmp / "d77"), "ready D77 project opened")
            x.show_route(RDF_ROUTE)
            x.rdf_button.click()
            check(len(w.project.rdf) == 133 and w.project.shacl_report.conforms
                  and traceability(w.project.rdf, w.project.provenance).complete,
                  "D77: 133 triples (documentary coverage evaluation), SHACL conforms, "
                  "every triple traceable")
            # 9. a non-historical semantic profile
            pub = examples / "publications"
            shutil.copyfile(pub / "source" / "publications.txt", tmp / "publications.txt")
            w.dirty = False
            check(w.new_semantic_project(tmp / "publications.txt",
                                         pub / "profile" / "publications-profile.zip")
                  and w.project.profile.categorised,
                  "new semantic project, publications profile package imported")
        report["ok"] = True
    except Exception:  # report every failure in the file, not on a console
        report["ok"] = False
        report["error"] = traceback.format_exc()
    finally:
        w.dirty = False
        w.close()
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0 if report["ok"] else 1
