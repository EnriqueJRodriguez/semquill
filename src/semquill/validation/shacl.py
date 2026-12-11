"""SHACL validation delegated to pySHACL, adapted to ValidationReport.

The only module that imports pySHACL. Results are kept structured (focus
node, path, value, shape, constraint component, severity); pySHACL's own
``conforms`` verdict is preserved rather than inferred from the results.
Tracing to the documentary layer is done separately (provenance.trace).
"""

from __future__ import annotations

from rdflib import RDF, SH, Graph
from rdflib.term import Node

from semquill.validation.result import Layer, Severity, ValidationReport, ValidationResult
from semquill.validation.shapes import ShapesGraph

SEVERITIES = {
    SH.Violation: Severity.VIOLATION,
    SH.Warning: Severity.WARNING,
    SH.Info: Severity.INFO,
}


class SHACLExecutionError(RuntimeError):
    """Validation could not be executed (as opposed to: the data does not conform)."""


def validate_shacl(data: Graph, shapes: ShapesGraph) -> ValidationReport:
    import pyshacl  # imported lazily: heavy, and only needed here

    try:
        conforms, results_graph, _text = pyshacl.validate(
            data,
            shacl_graph=shapes.graph,
            inference="none",
            abort_on_first=False,
            inplace=False,
        )
    except Exception as exc:  # any pySHACL failure is an execution error
        raise SHACLExecutionError(f"SHACL validation failed to run: {exc}") from exc
    if not isinstance(conforms, bool) or not isinstance(results_graph, Graph):
        raise SHACLExecutionError("unexpected pySHACL result")

    results = [_result(results_graph, r)
               for r in results_graph.subjects(RDF.type, SH.ValidationResult)]
    results.sort(key=lambda r: (str(r.focus_node), str(r.result_path),
                                str(r.constraint), r.message, str(r.value)))
    return ValidationReport(Layer.SHACL, conforms, tuple(results))


def _result(g: Graph, node: Node) -> ValidationResult:
    severity_term = g.value(node, SH.resultSeverity)
    # SHACL allows custom severities; any result still means non-conformance,
    # so unknown terms are treated as violations and the term is preserved.
    severity = SEVERITIES.get(severity_term, Severity.VIOLATION)
    messages = sorted(str(m) for m in g.objects(node, SH.resultMessage))
    focus = g.value(node, SH.focusNode)
    component = g.value(node, SH.sourceConstraintComponent)
    return ValidationResult(
        layer=Layer.SHACL,
        severity=severity,
        message="; ".join(messages) or str(component),
        target=str(focus) if focus is not None else None,
        constraint=str(component) if component is not None else None,
        focus_node=focus,
        result_path=g.value(node, SH.resultPath),
        source_shape=g.value(node, SH.sourceShape),
        value=g.value(node, SH.value),
        severity_term=severity_term,
    )
