"""Human-readable explanations for well-understood SHACL constraint components.

Each explanation is built only from the SHACL result (focus node, path,
value, component) and the parameters of its source shape in the loaded
shapes graph. If a required piece of information is missing or ambiguous,
no explanation is produced and the original SHACL message stands alone.
"""

from __future__ import annotations

from dataclasses import dataclass

from rdflib import SH, Graph, Literal, URIRef

from semquill.validation.result import Layer, ValidationResult
from semquill.validation.shape_inspect import ShapeDescription, short

NODE_KINDS = {
    SH.IRI: "an IRI",
    SH.Literal: "a literal",
    SH.BlankNode: "a blank node",
    SH.BlankNodeOrIRI: "an IRI or a blank node",
    SH.BlankNodeOrLiteral: "a blank node or a literal",
    SH.IRIOrLiteral: "an IRI or a literal",
}


@dataclass(frozen=True)
class Explanation:
    title: str
    text: str


def explain(result: ValidationResult, shape: ShapeDescription, shapes: Graph,
            focus_label: str | None = None) -> Explanation | None:
    if result.layer is not Layer.SHACL or result.constraint is None or not shape.resolved:
        return None
    component = URIRef(result.constraint)
    path = result.result_path if isinstance(result.result_path, URIRef) else None
    focus = short(result.focus_node, shapes)
    resource = (f"The resource representing “{focus_label}” ({focus})"
                if focus_label else f"The resource {focus}")
    p = short(path, shapes) if path is not None else None

    if component == SH.MinCountConstraintComponent:
        n = _int(shape.parameter(SH.minCount))
        if path is None or n is None:
            return None
        lack = f"does not have a {p} value" if n == 1 else f"has fewer than {n} values for {p}"
        return Explanation(
            "Missing required property" if n == 1 else "Too few values",
            f"{resource} {lack}.\nThe active SHACL shape requires at least {n} "
            f"value{'s' if n != 1 else ''} for this property (sh:minCount {n}).")

    if component == SH.MaxCountConstraintComponent:
        n = _int(shape.parameter(SH.maxCount))
        if path is None or n is None:
            return None
        return Explanation(
            "Too many values",
            f"{resource} has more than {n} value{'s' if n != 1 else ''} for {p}.\n"
            f"The active SHACL shape allows at most {n} (sh:maxCount {n}).")

    if result.value is None:
        return None
    value = short(result.value, shapes)
    subject = f"The value {value} of {p} on {focus}" if p else f"The focus node {value}"

    if component == SH.DatatypeConstraintComponent:
        datatype = shape.parameter(SH.datatype)
        if datatype is None:
            return None
        return Explanation("Wrong datatype", f"{subject} is not a valid literal of datatype "
                           f"{short(datatype, shapes)} required by the shape (sh:datatype).")
    if component == SH.ClassConstraintComponent:
        cls = shape.parameter(SH["class"])
        if cls is None:
            return None
        return Explanation("Value of the wrong class", f"{subject} is not declared as an "
                           f"instance of {short(cls, shapes)} in the RDF graph (sh:class).")
    if component == SH.NodeKindConstraintComponent:
        kind = shape.parameter(SH.nodeKind)
        if kind not in NODE_KINDS:
            return None
        return Explanation("Wrong kind of node", f"{subject} is not {NODE_KINDS[kind]} "
                           f"(sh:nodeKind {short(kind, shapes)}).")
    if component == SH.PatternConstraintComponent:
        pattern = shape.parameter(SH.pattern)
        if not isinstance(pattern, Literal):
            return None
        return Explanation("Value does not match the required pattern",
                           f"{subject} does not match the regular expression "
                           f"“{pattern}” (sh:pattern).")
    return None


def _int(term) -> int | None:
    if isinstance(term, Literal) and isinstance(term.toPython(), int):
        return term.toPython()
    return None
