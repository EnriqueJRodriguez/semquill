"""The Traceability result of Export → RDF / Turtle: a measured indicator
(not an instruction), its states and details, the instruction kept above the triple
table, and evidence → annotation navigation (offscreen widget tests; not a manual
session)."""

import shutil
from pathlib import Path

import pytest
from PySide6.QtCore import QUrl
from rdflib import Literal, URIRef

from semquill.gui.export_view import INFO, NOT_RUN, OK, RDF_ROUTE, STALE, WARNING


ROOT = Path(__file__).parents[2]
INSTRUCTION = "Select a triple to see the annotation and evidence it comes from"


@pytest.fixture
def d93(window, tmp_path):
    shutil.copytree(ROOT / "examples" / "d93" / "project", tmp_path / "d93")
    assert window.open_project_dir(tmp_path / "d93"), window.messages
    window.export_panel.show_route(RDF_ROUTE)
    return window


def trace(w):
    return w.export_panel.rdf_rows["trace"]


def test_not_calculated_before_rdf_then_complete(d93):
    w = d93
    assert trace(w).level == NOT_RUN and "not calculated" in trace(w).state.text()
    w.export_panel.rdf_button.click()
    assert w.messages == [], w.messages
    text = trace(w).state.text()
    assert trace(w).level == OK
    assert "108/108 triples with recorded provenance (100%)" in text
    assert "select a triple" not in text.lower()  # a result, not an instruction
    trace(w).details.click()
    assert "108 of 108 distinct triples" in w.last_details
    assert "more than one derivation" in w.last_details


def test_partial_traceability_warns_and_details_name_the_triples(d93):
    w = d93
    w.export_panel.rdf_button.click()
    extra = (URIRef("http://example.org/x"), URIRef("http://example.org/p"), Literal("z"))
    w.project.rdf.add(extra)  # a triple the provenance store knows nothing about
    w.refresh()
    assert trace(w).level == WARNING
    assert "108/109 triples with recorded provenance (99%)" in trace(w).state.text()
    assert "1 without recorded provenance" in trace(w).state.text()
    trace(w).details.click()
    assert "Triples without recorded provenance (1):" in w.last_details
    assert '"z"' in w.last_details


def test_empty_graph_is_not_applicable(d93):
    w = d93
    w.export_panel.rdf_button.click()
    w.project.rdf.remove((None, None, None))
    w.refresh()
    assert trace(w).level == INFO and "not applicable" in trace(w).state.text()


def test_out_of_date_rdf_makes_traceability_out_of_date(d93):
    w = d93
    w.export_panel.rdf_button.click()
    w.load_mapping_file(ROOT / "examples" / "d93" / "mapping" / "mapping.json")
    assert trace(w).level == STALE and "out of date" in trace(w).state.text()
    trace(w).details.click()
    assert "out of date" in w.last_details


def test_instruction_above_the_table_and_evidence_navigates(d93):
    w = d93
    w.export_panel.rdf_button.click()
    view = w.triple_view
    assert INSTRUCTION in view.summary.text()
    p = w.project
    row = next(i for i, t in enumerate(view.triples)
               if any(o.evidence and o.annotation_id for o in w.triple_origins(t)))
    view.select_triple(row)
    assert "evidence:" in view.origin.toHtml()  # the provenance panel is kept
    origin = next(o for o in w.triple_origins(view.triples[row]) if o.annotation_id)
    view.origin.anchorClicked.emit(QUrl(origin.annotation_id))
    assert w.workspace_tabs.currentWidget() is w.annotate_page
    assert w.source_view.focused_target == p.annotation(origin.annotation_id).target
