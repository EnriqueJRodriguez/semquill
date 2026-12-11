"""Shape inspection and constraint explanations, built only from result + shapes data."""

import pytest
from rdflib import SH, Literal, URIRef

from semquill.validation.explain import explain
from semquill.validation.result import Layer, Severity, ValidationResult
from semquill.validation.shape_inspect import GRAPH_DERIVED_NOTE, describe_shape, short
from semquill.validation.shapes import ShapesGraph

EX = "https://example.org/shapes#"
FOCUS = URIRef("https://example.org/id/x")
P = URIRef("https://schema.org/p")

SHAPES = ShapesGraph.from_bytes(b"""
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix schema: <https://schema.org/> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix ex: <https://example.org/shapes#> .
ex:Min sh:path schema:p ; sh:minCount 2 .
ex:Max sh:path schema:p ; sh:maxCount 1 .
ex:Dt sh:path schema:p ; sh:datatype xsd:date .
ex:Cls sh:path schema:p ; sh:class schema:Place .
ex:Kind sh:path schema:p ; sh:nodeKind sh:IRI .
ex:Pat sh:path schema:p ; sh:pattern "^[0-9]{4}$" .
ex:Len sh:path schema:p ; sh:minLength 3 .
ex:Ambiguous sh:path schema:p ; sh:minCount 1, 2 .
ex:Nested a sh:NodeShape ; sh:or ( [ sh:path schema:p ; sh:minCount 1 ] [ sh:class schema:Place ] ) .
""", "s.ttl").graph


def result(shape, component, value=None, path=P, message="original message"):
    return ValidationResult(Layer.SHACL, Severity.VIOLATION, message, str(FOCUS),
                            str(component), focus_node=FOCUS, result_path=path,
                            source_shape=URIRef(EX + shape), value=value)


def explained(shape, component, value=None, **kw):
    r = result(shape, component, value, **kw)
    return explain(r, describe_shape(SHAPES, r.source_shape), SHAPES)


@pytest.mark.parametrize("shape, component, value, title, fragments", [
    ("Min", SH.MinCountConstraintComponent, None, "Too few values",
     ["fewer than 2 values for schema:p", "sh:minCount 2"]),
    ("Max", SH.MaxCountConstraintComponent, None, "Too many values",
     ["more than 1 value for schema:p", "sh:maxCount 1"]),
    ("Dt", SH.DatatypeConstraintComponent, Literal("x"), "Wrong datatype",
     ['"x" of schema:p', "datatype xsd:date"]),
    ("Cls", SH.ClassConstraintComponent, URIRef("https://e/y"), "Value of the wrong class",
     ["<https://e/y>", "schema:Place"]),
    ("Kind", SH.NodeKindConstraintComponent, Literal("y"), "Wrong kind of node",
     ["is not an IRI", "sh:nodeKind sh:IRI"]),
    ("Pat", SH.PatternConstraintComponent, Literal("18x"), "Value does not match the required pattern",
     ["^[0-9]{4}$", '"18x"']),
])
def test_supported_components(shape, component, value, title, fragments):
    e = explained(shape, component, value)
    assert e.title == title
    for fragment in fragments:
        assert fragment in e.text


@pytest.mark.parametrize("shape, component, value, kw", [
    ("Len", SH.MinLengthConstraintComponent, Literal("x"), {}),  # unsupported component
    ("Ambiguous", SH.MinCountConstraintComponent, None, {}),  # ambiguous parameter
    ("Dt", SH.DatatypeConstraintComponent, None, {}),  # value required but absent
    ("Min", SH.MinCountConstraintComponent, None, {"path": None}),  # no path
    ("Missing", SH.MinCountConstraintComponent, None, {}),  # unresolvable shape
])
def test_no_explanation_without_supporting_information(shape, component, value, kw):
    assert explained(shape, component, value, **kw) is None


def test_unresolvable_and_absent_shapes_degrade_gracefully():
    d = describe_shape(SHAPES, URIRef(EX + "Missing"))
    assert not d.resolved and d.identifier == "ex:Missing" and d.turtle == ""
    d = describe_shape(SHAPES, None)
    assert not d.resolved and d.term is None


def test_nested_blank_node_structures_are_shown():
    d = describe_shape(SHAPES, URIRef(EX + "Nested"))
    assert d.resolved and "sh:or" in d.turtle and "sh:minCount 1" in d.turtle
    assert "sh:class schema:Place" in d.turtle
    assert "original Turtle" in GRAPH_DERIVED_NOTE


def test_short_forms():
    assert short(P, SHAPES) == "schema:p"
    assert short(URIRef("https://nowhere.example/z"), SHAPES) == "<https://nowhere.example/z>"
    assert short(None) == ""
