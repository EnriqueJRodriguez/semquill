"""Project-level SHACL validation: states, staleness and error vs non-conformance."""

import pytest
from rdflib import URIRef

from semquill.domain.annotation import Target
from semquill.domain.artifacts import Artifact as A
from semquill.domain.artifacts import ArtifactState as S
from semquill.domain.artifacts import StaleArtifactError
from semquill.mapping.serialization import mapping_from_dict
from semquill.profiles.loader import builtin_profile
from semquill.project.project import Project
from semquill.validation.shacl import SHACLExecutionError
from semquill.validation.shapes import ShapesGraph

PREFIXES = "@prefix sh: <http://www.w3.org/ns/shacl#> . @prefix schema: <https://schema.org/> .\n"
REQUIRE_NAME = ShapesGraph.from_bytes((PREFIXES + """
<https://example.org/S> a sh:NodeShape ; sh:targetClass schema:Person ;
    sh:property [ sh:path schema:name ; sh:minCount 1 ] .""").encode(), "name.ttl")
REQUIRE_BIRTH = ShapesGraph.from_bytes((PREFIXES + """
<https://example.org/S> a sh:NodeShape ; sh:targetClass schema:Person ;
    sh:property [ sh:path schema:birthDate ; sh:minCount 1 ] .""").encode(), "birth.ttl")
BROKEN = ShapesGraph.from_bytes((PREFIXES + """
<https://example.org/S> a sh:NodeShape ; sh:targetClass schema:Person ;
    sh:property [ sh:path schema:name ; sh:minCount "lots" ] .""").encode(), "broken.ttl")


def mapping(cls="schema:Person"):
    return mapping_from_dict({
        "id": "m", "version": "1", "base": "https://example.org/id/",
        "namespaces": {"schema": "https://schema.org/"},
        "rules": [{"id": "person", "element": "persName",
                   "subject": {"source": "attribute", "attribute": "ref"},
                   "types": [cls],
                   "properties": [{"predicate": "schema:name", "source": "text"}]}],
    })


SEMANTIC = (A.RDF, A.PROVENANCE, A.SHACL_VALIDATION)


@pytest.fixture
def validated(source):
    project = Project(source, builtin_profile(), mapping=mapping(), shapes=REQUIRE_NAME)
    ann = project.annotate(Target("b1", 0, 12), "person", {"ref": "#ada"})
    project.generate_tei()
    project.generate_rdf()
    project.validate_shacl()
    return project, ann


def test_conforming_validation_is_current(validated):
    project, _ = validated
    assert project.shacl_report.conforms is True
    assert project.state(A.SHACL_VALIDATION) is S.CURRENT


def test_non_conformance_is_current_not_error(validated):
    project, ann = validated
    project.set_shapes(REQUIRE_BIRTH)
    report = project.validate_shacl()
    assert report.conforms is False
    assert project.state(A.SHACL_VALIDATION) is S.CURRENT
    (r,) = project.shacl_report.results
    assert r.focus_node == URIRef("https://example.org/id/ada")
    assert r.trace_target.id == ann.id  # traced through the project's provenance


def test_execution_failure_is_error(validated):
    project, _ = validated
    project.set_shapes(BROKEN)
    with pytest.raises(SHACLExecutionError):
        project.validate_shacl()
    assert project.state(A.SHACL_VALIDATION) is S.ERROR
    with pytest.raises(StaleArtifactError):
        project.shacl_report


def test_shapes_change_stales_only_shacl(validated):
    project, _ = validated
    project.set_shapes(REQUIRE_BIRTH)
    assert project.state(A.SHACL_VALIDATION) is S.STALE
    for a in (A.TEI, A.RDF, A.PROVENANCE):
        assert project.state(a) is S.CURRENT
    with pytest.raises(StaleArtifactError):
        project.shacl_report


def test_mapping_change_stales_rdf_provenance_shacl(validated):
    project, _ = validated
    project.set_mapping(mapping("schema:Thing"))
    assert all(project.state(a) is S.STALE for a in SEMANTIC)
    assert project.state(A.TEI) is S.CURRENT


def test_annotation_change_stales_everything_downstream(validated):
    project, ann = validated
    project.modify_annotation(ann.id, properties={"ref": "#lovelace"})
    assert all(project.state(a) is S.STALE for a in (A.TEI, *SEMANTIC))


def test_rdf_regeneration_does_not_revive_old_report(validated):
    project, _ = validated
    project.generate_rdf()
    assert project.state(A.SHACL_VALIDATION) is S.STALE
    with pytest.raises(StaleArtifactError):
        project.shacl_report
    project.validate_shacl()
    assert project.state(A.SHACL_VALIDATION) is S.CURRENT


def test_validation_requires_current_rdf_and_shapes(source):
    project = Project(source, builtin_profile(), mapping=mapping())
    project.annotate(Target("b1", 0, 12), "person", {"ref": "#ada"})
    project.generate_tei()
    with pytest.raises(StaleArtifactError):
        project.validate_shacl()  # RDF missing
    project.generate_rdf()
    with pytest.raises(StaleArtifactError):
        project.validate_shacl()  # shapes missing
    assert project.state(A.SHACL_VALIDATION) is S.MISSING
    with pytest.raises(TypeError):
        project.set_shapes("shapes.ttl")
