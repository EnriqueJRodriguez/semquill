import pytest
from rdflib import RDF, SH, Graph, Literal, Namespace, URIRef
from rdflib.compare import isomorphic

from semquill.validation.result import Layer, Severity
from semquill.validation.shacl import SHACLExecutionError, validate_shacl
from semquill.validation.shapes import ShapesError, ShapesGraph, load_shapes

SCHEMA = Namespace("https://schema.org/")
EX = Namespace("https://example.org/shapes#")
LORCA = URIRef("https://example.org/id/lorca")

SHAPES = b"""
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix schema: <https://schema.org/> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix ex: <https://example.org/shapes#> .

ex:PersonShape a sh:NodeShape ;
    sh:targetClass schema:Person ;
    sh:property ex:BirthDateShape, ex:NameShape, ex:NoteShape, ex:AliasShape .

ex:BirthDateShape sh:path schema:birthDate ; sh:minCount 1 ;
    sh:message "A person needs a birth date" .
ex:NameShape sh:path schema:name ; sh:datatype xsd:string ; sh:maxLength 10 .
ex:NoteShape sh:path schema:description ; sh:maxCount 0 ; sh:severity sh:Warning .
ex:AliasShape sh:path schema:alternateName ; sh:maxCount 0 ; sh:severity ex:Critical .
"""


@pytest.fixture
def shapes():
    return ShapesGraph.from_bytes(SHAPES, "persons.ttl")


def person(**props):
    g = Graph()
    g.add((LORCA, RDF.type, SCHEMA.Person))
    for p, o in props.items():
        g.add((LORCA, SCHEMA[p], o))
    return g


# --- ShapesGraph ---------------------------------------------------------------


def test_shapes_load_with_stable_checksum(tmp_path, shapes):
    path = tmp_path / "persons.ttl"
    path.write_bytes(SHAPES)
    loaded = load_shapes(path)
    assert loaded.data == SHAPES
    assert loaded.origin == "persons.ttl"
    assert loaded.checksum == shapes.checksum and loaded.checksum.startswith("sha256:")
    assert loaded == shapes
    assert isomorphic(loaded.graph, shapes.graph)
    assert (EX.PersonShape, RDF.type, SH.NodeShape) in loaded.graph


def test_shapes_graph_independent_of_location(tmp_path):
    data = b"@prefix sh: <http://www.w3.org/ns/shacl#> . <Shape> a sh:NodeShape ."
    for d in ("a", "b/c"):
        (tmp_path / d).mkdir(parents=True)
        (tmp_path / d / "s.ttl").write_bytes(data)
    a, b = load_shapes(tmp_path / "a" / "s.ttl"), load_shapes(tmp_path / "b/c" / "s.ttl")
    assert set(a.graph) == set(b.graph)


@pytest.mark.parametrize("data", [b"this is not turtle", b"@prefix sh: <x> . sh:A sh:B", b"\xff\xfe"])
def test_malformed_turtle_fails(data):
    with pytest.raises(ShapesError):
        ShapesGraph.from_bytes(data, "bad.ttl")


def test_missing_shapes_file_fails(tmp_path):
    with pytest.raises(ShapesError):
        load_shapes(tmp_path / "missing.ttl")


# --- adapter ---------------------------------------------------------------------


def test_conforming_graph(shapes):
    report = validate_shacl(person(name=Literal("Lorca"), birthDate=Literal("1898")), shapes)
    assert report.layer is Layer.SHACL
    assert report.conforms is True
    assert report.results == ()


def test_missing_property_result_is_structured(shapes):
    report = validate_shacl(person(name=Literal("Lorca")), shapes)
    assert report.conforms is False
    (r,) = report.results
    assert r.layer is Layer.SHACL
    assert r.severity is Severity.VIOLATION
    assert r.severity_term == SH.Violation
    assert r.focus_node == LORCA and r.target == str(LORCA)
    assert r.result_path == SCHEMA.birthDate
    assert r.source_shape == EX.BirthDateShape
    assert r.constraint == str(SH.MinCountConstraintComponent)
    assert r.value is None
    assert r.message == "A person needs a birth date"
    assert r.trace_targets == ()  # tracing is a separate step


def test_existing_value_result_preserves_value(shapes):
    long_name = Literal("Federico García Lorca")
    report = validate_shacl(person(name=long_name, birthDate=Literal("1898")), shapes)
    assert not report.conforms
    (r,) = report.results
    assert r.value == long_name
    assert r.result_path == SCHEMA.name
    assert r.source_shape == EX.NameShape
    assert r.constraint == str(SH.MaxLengthConstraintComponent)
    assert r.message  # pySHACL default message is preserved


def test_severities_preserved(shapes):
    g = person(name=Literal("Lorca"), birthDate=Literal("1898"),
               description=Literal("poet"), alternateName=Literal("Federico"))
    report = validate_shacl(g, shapes)
    by_path = {r.result_path: r for r in report.results}
    assert by_path[SCHEMA.description].severity is Severity.WARNING
    assert by_path[SCHEMA.description].severity_term == SH.Warning
    # unknown custom severity: conservative VIOLATION, original term kept
    assert by_path[SCHEMA.alternateName].severity is Severity.VIOLATION
    assert by_path[SCHEMA.alternateName].severity_term == EX.Critical
    assert report.conforms is False


def test_warning_only_reports_pyshacl_conformance():
    shapes = ShapesGraph.from_bytes(b"""
        @prefix sh: <http://www.w3.org/ns/shacl#> . @prefix schema: <https://schema.org/> .
        <https://example.org/S> a sh:NodeShape ; sh:targetClass schema:Person ;
          sh:property [ sh:path schema:description ; sh:maxCount 0 ; sh:severity sh:Warning ] .
    """, "w.ttl")
    report = validate_shacl(person(description=Literal("x")), shapes)
    assert len(report.results) == 1
    assert report.results[0].severity is Severity.WARNING
    # pySHACL's verdict is preserved, not inferred from the result list
    assert report.conforms is False


def test_results_are_deterministic(shapes):
    g = person(name=Literal("Federico García Lorca"), description=Literal("x"))
    assert validate_shacl(g, shapes).results == validate_shacl(g, shapes).results


def test_execution_failure_is_an_error_not_nonconformance():
    broken = ShapesGraph.from_bytes(b"""
        @prefix sh: <http://www.w3.org/ns/shacl#> . @prefix schema: <https://schema.org/> .
        <https://example.org/S> a sh:NodeShape ; sh:targetClass schema:Person ;
          sh:property [ sh:path schema:name ; sh:minCount "many" ] .
    """, "broken.ttl")
    with pytest.raises(SHACLExecutionError):
        validate_shacl(person(name=Literal("x")), broken)


def test_input_graph_not_modified(shapes):
    g = person(name=Literal("Lorca"))
    before = set(g)
    validate_shacl(g, shapes)
    assert set(g) == before
