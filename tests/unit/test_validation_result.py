import pytest

from semquill.domain.annotation import Target
from semquill.validation.result import Layer, Severity, TraceTarget, ValidationResult

A = TraceTarget("annotation", "ann-1", "ann-1", Target("b1", 0, 3), "person", "resource")
B = TraceTarget("annotation", "ann-2", "ann-2", Target("b2", 0, 3), "person", "resource")


def result(**kw):
    return ValidationResult(Layer.SHACL, Severity.VIOLATION, "m", "x", **kw)


def test_single_trace_is_unambiguous_both_ways():
    assert result(trace_target=A).trace_targets == (A,)
    assert result(trace_targets=(A,)).trace_target == A


def test_multiple_candidates_are_kept_and_not_collapsed():
    r = result(trace_targets=(A, B))
    assert r.trace_targets == (A, B)
    assert r.trace_target is None
    with pytest.raises(ValueError):
        result(trace_target=A, trace_targets=(A, B))


def test_no_trace():
    r = result()
    assert r.trace_target is None and r.trace_targets == ()


def test_trace_target_defaults_keep_tei_form():
    assert TraceTarget("annotation", "ann-1") == TraceTarget("annotation", "ann-1", None, None, None, None)
