"""The ready example projects open without any configuration and support the inspection
operations of the manual review protocol (examples/README.md). Offscreen widget tests on
the real window: they show the operations exist; they are not the manual review."""

import shutil
from pathlib import Path

import pytest

from semquill.gui.export_view import OK, RDF_ROUTE, TEI_ROUTE
from semquill.project import semantic as sem
from semquill.project import workflow as wf

ROOT = Path(__file__).parents[2]
EXAMPLES = ROOT / "examples"
CASES = [("d77", 133), ("d93", 108), ("prosopography", 54), ("publications", 14)]


@pytest.fixture
def opened(window, tmp_path, request):
    case = request.param
    shutil.copytree(EXAMPLES / case / "project", tmp_path / case)
    assert window.open_project_dir(tmp_path / case), window.messages
    return case, window


@pytest.mark.parametrize("opened,triples", CASES, indirect=["opened"])
def test_ready_project_supports_every_inspection_operation(opened, triples):
    case, w = opened
    m = sem.model(w.project)
    # entities and their mentions in the explorer
    assert w.explorer.list.count() == len(m.entities) > 0
    # an entity with relations: its card lists properties, relations and mentions
    entity = max(m.entities, key=lambda e: len(wf.overview(
        e, w.project.annotations, w.project.source, m.roles, list(m.entities)).outgoing))
    w.select_entity(entity.key)
    card = w.context.card
    assert card.title.text() == entity.label
    assert card.relations_list.count() > 0 and card.mentions_list.count() > 0
    # the passage of a mention is located in the text
    mention = w.project.annotation(entity.mentions[0])
    w.navigate_to_annotation(mention.id)
    cursor = w.source_view.textCursor()
    assert cursor.selectedText().replace(" ", "\n") == mention.annotated_text(
        w.project.source)
    # TEI, RDF, SHACL with one action each, from the project's own mapping and shapes
    x = w.export_panel
    x.show_route(TEI_ROUTE)
    x.tei_button.click()
    assert [x.tei_rows[k].level for k in ("generation", "validity", "conservation")] == [
        OK, OK, OK]
    x.show_route(RDF_ROUTE)
    x.rdf_button.click()
    assert w.messages == [], w.messages
    assert f"{triples} triple(s)" in x.rdf_rows["generation"].state.text()
    assert x.rdf_rows["shacl"].level == OK and "conforms" in x.rdf_rows["shacl"].state.text()
    # provenance of a generated triple: the annotation and evidence it comes from
    w.triple_view.select_triple(0)
    assert "derivation" in w.triple_view.origin.toHtml()


@pytest.mark.parametrize("opened", ["d77"], indirect=True)
def test_regularised_forms_and_numbers_are_visible_and_editable(opened):
    case, w = opened
    m = sem.model(w.project)
    occupation = next(e for e in m.entities if e.identity == "#D77Oc1")
    w.select_entity(occupation.key)
    rows = [w.context.card.properties_list.item(i).text()
            for i in range(w.context.card.properties_list.count())]
    assert any(r.startswith("Regularised form: Oriz") for r in rows)
    sem.set_entity_value(w.project, occupation.key, sem.REGULARISED, "Oriz (edited)")
    assert w.project.annotation(occupation.mentions[0]).regularised == "Oriz (edited)"
    # the number is text markup: shown and edited in the advanced editor
    number = next(a for a in w.project.annotations if a.type == "number")
    w.context.show_advanced(True)
    assert w.annotation_panel.select(number.id)
    assert w.annotation_panel.form.input("value").text() == "43"
