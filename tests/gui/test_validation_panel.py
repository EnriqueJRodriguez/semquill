"""ValidationPanel: verdict vs freshness, compact table, inspector, 0/1/N candidates."""

import pytest
from rdflib import BNode, URIRef

from semquill.domain.annotation import Target
from semquill.domain.artifacts import ArtifactState as S
from semquill.gui.validation_panel import (
    NO_REPAIR,
    NO_SOURCE,
    ValidationPanel,
    Verdict,
    verdict_of,
)
from semquill.project.project import Diagnosis
from semquill.project.repair import MISSING, SUPPLIES, RepairCandidate, RepairGuidance
from semquill.validation.explain import Explanation
from semquill.validation.result import (
    Layer,
    Severity,
    TraceTarget,
    ValidationReport,
    ValidationResult,
)
from semquill.validation.shape_inspect import GRAPH_DERIVED_NOTE, ShapeDescription

T1 = TraceTarget("annotation", "ann-1", "ann-1", Target("b1", 0, 5), "person", "resource")
T2 = TraceTarget("annotation", "ann-2", "ann-2", Target("b2", 3, 8), "person", "resource")
LORCA = URIRef("https://example.org/id/lorca")
BIRTH = URIRef("https://schema.org/birthDate")
MINCOUNT = "http://www.w3.org/ns/shacl#MinCountConstraintComponent"
LONG = "A person must have a birth date. " * 20


def shacl(*traces, message="missing birth date", shape=None):
    return ValidationResult(Layer.SHACL, Severity.VIOLATION, message, str(LORCA), MINCOUNT,
                            trace_targets=traces, focus_node=LORCA, result_path=BIRTH,
                            source_shape=shape)


def candidate(annotation_id, kind=MISSING):
    return RepairCandidate(kind, annotation_id, "when", "person", annotation_id, "persName",
                           str(BIRTH), "schema:birthDate", None, None, "reads @when; empty")


TEI_RESULT = ValidationResult(Layer.TEI, Severity.VIOLATION, "bad @when", "ann-9",
                              trace_target=TraceTarget("annotation", "ann-9"))


@pytest.fixture
def panel(qapp):
    p = ValidationPanel()
    p.navigated, p.repairs = [], []
    p.navigate_requested.connect(p.navigated.append)
    p.repair_requested.connect(p.repairs.append)
    return p


def show(panel, *results, tei_state=S.CURRENT, shacl_state=S.CURRENT):
    tei = [r for r in results if r.layer is Layer.TEI]
    sh = [r for r in results if r.layer is Layer.SHACL]
    panel.set_reports((tei_state, ValidationReport(Layer.TEI, not tei, tuple(tei))),
                      (shacl_state, ValidationReport(Layer.SHACL, not sh, tuple(sh))))


def with_diagnosis(panel, repair, shape=None, explanation=None):
    shape = shape or ShapeDescription(URIRef("https://example.org/shapes#Birth"),
                                      "ex:Birth", True,
                                      "ex:Birth sh:minCount 1 ;\n    sh:path schema:birthDate .")
    panel.diagnose = lambda r: Diagnosis(r, shape, explanation, repair)


# --- verdict vs freshness ------------------------------------------------------------
@pytest.mark.parametrize("state, conforms, verdict", [
    (S.CURRENT, True, Verdict.CONFORMS), (S.CURRENT, False, Verdict.DOES_NOT_CONFORM),
    (S.STALE, False, Verdict.NOT_RUN), (S.MISSING, None, Verdict.NOT_RUN),
    (S.ERROR, None, Verdict.EXECUTION_ERROR),
])
def test_verdict_is_independent_of_freshness(state, conforms, verdict):
    report = None if conforms is None else ValidationReport(Layer.SHACL, conforms)
    assert verdict_of(state, report) is verdict


def test_current_non_conforming_is_not_shown_as_success(panel):
    show(panel, shacl(T1))
    text = panel.shacl_label.text()
    assert text.startswith("✖") and "DOES NOT CONFORM · 1 violation · report CURRENT" in text
    assert "c92a2a" in panel.shacl_label.styleSheet()  # not green
    panel.set_focus_layer(Layer.SHACL)
    assert "SHACL validation: 1 violation" in panel.summary_title.text()
    assert "does not conform to the loaded shapes" in panel.summary_text.text()


def test_current_conforming(panel):
    show(panel)
    assert "✔ RDF (SHACL): CONFORMS · report CURRENT" == panel.shacl_label.text()
    assert "2b8a3e" in panel.shacl_label.styleSheet()
    assert panel.table.rowCount() == 0
    panel.set_focus_layer(Layer.SHACL)
    assert "SHACL validation passed" in panel.summary_title.text()
    assert "No validation violations were reported." in panel.summary_text.text()
    panel.set_focus_layer(Layer.TEI)
    assert "TEI validation passed" in panel.summary_title.text()
    assert "conforms to the selected Relax NG schema" in panel.summary_text.text()


@pytest.mark.parametrize("state, words", [
    (S.STALE, ["NOT RUN on the current inputs", "STALE"]),
    (S.MISSING, ["NOT RUN"]),
    (S.ERROR, ["EXECUTION ERROR"]),
])
def test_non_current_reports_are_not_listed(panel, state, words):
    show(panel, TEI_RESULT, shacl(T1), shacl_state=state)
    assert panel.table.rowCount() == 1  # only the current TEI result
    assert panel.results == [TEI_RESULT]
    for word in words:
        assert word in panel.shacl_label.text()
    assert "CONFORMS" not in panel.shacl_label.text()  # neither verdict implied
    panel.set_focus_layer(Layer.SHACL)
    assert "1 violation" not in panel.summary_title.text()


def test_execution_error_differs_from_non_conformance(panel):
    show(panel, shacl_state=S.ERROR)
    panel.set_focus_layer(Layer.SHACL)
    assert "could not run" in panel.summary_title.text()
    assert "not a conformance verdict" in panel.summary_text.text()


# --- table and inspector ----------------------------------------------------------
def test_compact_columns_with_full_values_in_tooltips(panel):
    show(panel, TEI_RESULT, shacl(T1, message=LONG))
    assert panel.table.rowCount() == 2
    row = [panel.table.item(1, c).text() for c in range(panel.table.columnCount())]
    assert row == ["SHACL", "Violation", "MinCount", str(LORCA), str(BIRTH), "1 location"]
    assert MINCOUNT in panel.table.item(1, 2).toolTip()
    assert LONG.strip() in panel.table.item(1, 3).toolTip()


def test_inspector_shows_full_message_terms_and_shape(panel):
    with_diagnosis(panel, RepairGuidance((candidate("ann-1"),), True),
                   explanation=Explanation("Missing required property", "Line one.\nLine two."))
    show(panel, shacl(T1, message=LONG))
    panel.select_result(0)
    plain = panel.inspector.toPlainText()
    assert "Missing required property" in plain and "Line two." in plain
    assert str(LORCA) in plain and str(BIRTH) in plain  # affected resource/property
    assert MINCOUNT not in plain  # technical terms are disclosed progressively
    assert panel.technical.isHidden() and panel.technical_toggle.isEnabled()
    panel.technical_toggle.click()
    assert not panel.technical.isHidden()
    html = panel.technical.toPlainText()
    assert LONG.strip() in " ".join(html.split())  # full, wrapped original message
    for text in (str(LORCA), str(BIRTH), MINCOUNT, "ex:Birth", "sh:minCount 1",
                 "Responsible SHACL constraint", GRAPH_DERIVED_NOTE):
        assert text in html
    assert panel.technical.lineWrapMode() != panel.technical.LineWrapMode.NoWrap


def test_unresolvable_shape_degrades_gracefully(panel):
    shape = ShapeDescription(BNode("gone"), "_:gone (blank node)", False)
    with_diagnosis(panel, RepairGuidance(note="no rule"), shape=shape)
    show(panel, shacl(T1, shape=BNode("gone")))
    panel.select_result(0)
    html = panel.technical.toPlainText()
    assert "_:gone (blank node)" in html and "could not be resolved" in html
    assert "SHACL reports: missing birth date" in panel.inspector.toPlainText()
    assert "Responsible SHACL constraint" not in html


# --- documentary origins (0/1/N) ------------------------------------------------------
def test_single_candidate_navigates_directly(panel):
    show(panel, shacl(T1))
    panel.select_result(0)
    assert panel.navigated == [T1]
    assert panel.candidate_traces() == [T1]
    panel.select_result(0)  # selecting it again navigates again
    assert panel.navigated == [T1, T1]


def test_multiple_candidates_listed_and_selectable(panel):
    show(panel, shacl(T1, T2))
    panel.select_result(0)
    assert panel.navigated == []  # no arbitrary choice
    assert panel.candidate_traces() == [T1, T2]
    assert "2 candidate derivations" in panel.origins_label.text()
    assert "none is assumed to be the cause" in panel.origins_label.text()
    panel.choose_candidate(1)
    assert panel.navigated == [T2]
    panel.choose_candidate(0)
    assert panel.navigated == [T2, T1]


def test_zero_candidates_shown_without_navigation(panel):
    show(panel, shacl())
    panel.select_result(0)
    assert panel.navigated == []
    assert panel.candidate_traces() == []
    assert panel.origins.topLevelItem(0).text(0) == NO_SOURCE
    panel.choose_candidate(0)  # clicking the note does nothing
    assert panel.navigated == []
    assert panel.table.item(0, 5).text() == "none"


# --- repair candidates ------------------------------------------------------------------
def test_unique_established_candidate_is_requested(panel):
    c = candidate("ann-1")
    with_diagnosis(panel, RepairGuidance((c,), True))
    show(panel, shacl(T1))
    panel.select_result(0)
    assert panel.repairs == [c]
    text = panel.repair_label.text()
    assert "generates schema:birthDate from TEI @when, which is empty" in text
    assert "Nothing is filled in automatically" in text


def test_several_candidates_are_offered_not_chosen(panel):
    c1, c2 = candidate("ann-1"), candidate("ann-2")
    with_diagnosis(panel, RepairGuidance((c1, c2), True))
    show(panel, shacl(T1, T2))
    panel.select_result(0)
    assert panel.repairs == [] and panel.repair_candidates() == [c1, c2]
    panel.choose_repair(1)
    assert panel.repairs == [c2]


def test_value_supplier_is_not_presented_as_cause(panel):
    c = candidate("ann-1", SUPPLIES)
    with_diagnosis(panel, RepairGuidance((c,), False))
    show(panel, shacl(T1))
    panel.select_result(0)
    assert panel.repairs == []  # not highlighted automatically
    assert "not necessarily the cause" in panel.repair_label.text()
    assert panel.repair_candidates() == [c]


def test_no_candidate_is_stated(panel):
    with_diagnosis(panel, RepairGuidance(note="No rule of the active mapping generates it."))
    show(panel, shacl(T1))
    panel.select_result(0)
    assert panel.repairs == [] and panel.repair_candidates() == []
    assert NO_REPAIR in panel.repair_label.text()
    assert "No rule of the active mapping" in panel.repair_label.text()


def test_tei_results_have_no_repair_section(panel):
    show(panel, TEI_RESULT)
    panel.select_result(0)
    assert panel.repair_list.isHidden()
    assert "bad @when" in panel.inspector.toPlainText()


# --- structured documentary origins ----------------------------------------------------
def origin_for(trace, **overrides):
    from semquill.project.origin import DocumentaryOrigin

    values = dict(passage="Federico", source_target=trace.source_target,
                  annotation_id=trace.id, annotation_type="person",
                  annotation_label="Personal name", tei_element="persName",
                  tei_node_id=trace.tei_node_id, mapping_rule_id=trace.mapping_rule_id,
                  via=trace.via)
    values.update(overrides)
    return DocumentaryOrigin(trace, **values)


def test_origin_is_structured_with_expandable_technical_details(panel):
    panel.origin = origin_for
    show(panel, shacl(T1))
    panel.select_result(0)
    item = panel.origins.topLevelItem(0)
    assert [item.text(c) for c in range(4)] == ["Federico", "Personal name", "persName", "person"]
    assert "—" not in item.text(0) and "@" not in item.text(0)  # no concatenated sentence
    assert item.child(0).text(0) == "Technical details" and not item.isExpanded()
    details = panel.origin_details(0)
    assert details["Annotation ID"] == "ann-1"
    assert details["TEI node ID (xml:id)"] == "ann-1"
    assert details["Source location"] == "block b1, characters 0–5"
    assert details["Trace mechanism"].startswith("resource provenance")
    assert panel.navigated == [T1]


def test_triple_provenance_is_named(panel):
    triple = TraceTarget("annotation", "ann-1", "ann-1", Target("b1", 0, 5), "person", "triple")
    panel.origin = origin_for
    show(panel, shacl(triple))
    panel.select_result(0)
    assert panel.origin_details(0)["Trace mechanism"].startswith("triple provenance")


def test_unknown_origin_parts_are_left_empty(panel):
    panel.origin = lambda t: origin_for(t, passage=None, annotation_id=None,
                                        annotation_label=None, tei_element=None,
                                        tei_node_id=None, mapping_rule_id=None,
                                        source_target=None)
    show(panel, shacl(T1))
    panel.select_result(0)
    item = panel.origins.topLevelItem(0)
    assert [item.text(c) for c in range(4)] == ["", "", "", ""]
    details = panel.origin_details(0)
    for key in ("Annotation ID", "TEI node ID (xml:id)", "Source location", "Mapping rule ID"):
        assert key not in details
    assert details["Provenance record"] == "annotation ann-1"


def test_origin_without_project_context_shows_raw_record(panel):
    show(panel, shacl(T1))  # default origin callback returns None
    panel.select_result(0)
    assert panel.origin_details(0) == {"Provenance record": "annotation ann-1"}
    assert panel.candidate_traces() == [T1]


def test_clicking_technical_details_navigates_to_its_origin(panel):
    panel.origin = origin_for
    show(panel, shacl(T1, T2))
    panel.select_result(0)
    details = panel.origins.topLevelItem(1).child(0)
    panel._origin_clicked(details.child(0))
    assert panel.navigated == [T2]


def test_verified_change_section(panel):
    from semquill.project.repair import VerifiedRepair

    v = VerifiedRepair("ann-1", "Federico", "when", "1898", str(BIRTH), "schema:birthDate",
                       '"1898"^^<http://www.w3.org/2001/XMLSchema#gYear>', "person", True, 0)
    panel.set_verified(v)
    text = panel.verified_label.text()
    assert not panel.verified_label.isHidden()
    for fragment in ("Verified change", "@when = 1898", "schema:birthDate", "conforms",
                     "does not by itself prove"):
        assert fragment in text
    panel.set_verified(None)
    assert panel.verified_label.isHidden()
