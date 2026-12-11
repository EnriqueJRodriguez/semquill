"""Boundary: TEI -> Relax NG validation -> ValidationResult."""

import json

import pytest

from semquill.domain.annotation import AnnotationSet, Target
from semquill.profiles.loader import builtin_profile, load_profile
from semquill.tei.generator import generate_tei
from semquill.validation.relaxng import SchemaError, validate_tei
from semquill.validation.result import Layer, Severity, TraceTarget


@pytest.fixture
def profile():
    return builtin_profile()


def test_valid_tei_conforms(source, profile):
    anns = AnnotationSet(source, profile)
    anns.create(Target("b1", 0, 12), "person", {"ref": "https://example.org/ada"})
    anns.create(Target("b2", 8, 12), "date", {"when": "1843"})
    report = validate_tei(generate_tei(source, anns, profile), profile.schema_path)
    assert report.layer is Layer.TEI
    assert report.conforms and report.results == ()


def test_invalid_attribute_traced_to_annotation(source, profile):
    anns = AnnotationSet(source, profile)
    bad = anns.create(Target("b2", 8, 12), "date", {"when": "eighteen-forty-three"})
    doc = generate_tei(source, anns, profile)
    report = validate_tei(doc, profile.schema_path)
    assert not report.conforms
    r = report.results[0]
    assert r.severity is Severity.VIOLATION
    assert "when" in r.message
    assert r.constraint
    assert r.target == doc.annotation_to_xml_id[bad.id]
    assert r.trace_target == TraceTarget("annotation", bad.id)


def test_element_not_in_schema_is_detected(source, tmp_path):
    builtin = builtin_profile()
    (tmp_path / "p.json").write_text(json.dumps({
        "id": "extra", "version": "1", "schema": str(builtin.schema_path),
        "rules": [{"id": "title", "annotation_type": "title", "element": "title"}],
    }), encoding="utf-8")
    profile = load_profile(tmp_path / "p.json")
    anns = AnnotationSet(source, profile)
    anns.create(Target("b1", 0, 3), "title")
    report = validate_tei(generate_tei(source, anns, profile), profile.schema_path)
    assert not report.conforms
    assert any(r.trace_target is not None for r in report.results)
    traced = {r.trace_target for r in report.results if r.trace_target}
    assert traced <= {TraceTarget("annotation", a.id) for a in anns} | {TraceTarget("block", "b1")}


def test_revalidation_reflects_changes(source, profile):
    anns = AnnotationSet(source, profile)
    a = anns.create(Target("b2", 8, 12), "date", {"when": "soon"})
    assert not validate_tei(generate_tei(source, anns, profile), profile.schema_path).conforms
    anns.modify(a.id, properties={"when": "1843"})
    assert validate_tei(generate_tei(source, anns, profile), profile.schema_path).conforms


def test_bad_schema_raises(source, profile, tmp_path):
    doc = generate_tei(source, [], profile)
    with pytest.raises(SchemaError):
        validate_tei(doc, tmp_path / "missing.rng")
    broken = tmp_path / "broken.rng"
    broken.write_text("<grammar xmlns='http://relaxng.org/ns/structure/1.0'/>", encoding="utf-8")
    with pytest.raises(SchemaError):
        validate_tei(doc, broken)


def test_persname_may_carry_when(source, profile):
    anns = AnnotationSet(source, profile)
    a = anns.create(Target("b1", 0, 12), "person", {"ref": "#ada", "when": "1815"})
    doc = generate_tei(source, anns, profile)
    assert doc.node_for_annotation(a.id).get("when") == "1815"
    assert validate_tei(doc, profile.schema_path).conforms
    anns.modify(a.id, properties={"when": "December 1815"})
    report = validate_tei(generate_tei(source, anns, profile), profile.schema_path)
    assert not report.conforms
    assert report.results[0].trace_target == TraceTarget("annotation", a.id)
