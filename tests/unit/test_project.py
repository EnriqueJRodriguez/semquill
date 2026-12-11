import pytest

from semquill.domain.annotation import AnnotationError, Target
from semquill.domain.artifacts import Artifact as A, ArtifactState as S, StaleArtifactError
from semquill.domain.profile import TEIProfile
from semquill.profiles.loader import builtin_profile
from semquill.project.project import Project
from semquill.tei.generator import TEIGenerationError
from semquill.validation.relaxng import SchemaError


@pytest.fixture
def project(source):
    return Project(source, builtin_profile())


def test_new_project_states(project):
    assert project.state(A.SOURCE) is S.CURRENT
    assert project.state(A.ANNOTATIONS) is S.CURRENT
    assert project.state(A.TEI) is S.MISSING
    with pytest.raises(StaleArtifactError):
        project.tei
    with pytest.raises(StaleArtifactError):
        project.validate_tei()


def test_pipeline_and_staleness(project):
    a = project.annotate(Target("b1", 0, 12), "person")
    project.generate_tei()
    project.validate_tei()
    assert project.tei_report.conforms
    assert project.state(A.TEI_VALIDATION) is S.CURRENT

    for change in (
        lambda: project.modify_annotation(a.id, properties={"ref": "https://x.org/a"}),
        lambda: project.annotate(Target("b2", 0, 6), "place"),
        lambda: project.delete_annotation(a.id),
    ):
        change()
        assert project.state(A.TEI) is S.STALE
        assert project.state(A.TEI_VALIDATION) is S.STALE
        with pytest.raises(StaleArtifactError):
            project.tei
        with pytest.raises(StaleArtifactError):
            project.tei_report
        project.generate_tei()
        assert project.state(A.TEI_VALIDATION) is S.STALE  # regenerated TEI not yet validated
        project.validate_tei()


def test_rejected_edit_does_not_stale(project):
    project.generate_tei()
    with pytest.raises(AnnotationError):
        project.annotate(Target("b1", 0, 3), "not-in-profile")
    assert project.state(A.TEI) is S.CURRENT


def test_errors_mark_error_state(source, tmp_path):
    bad_schema = TEIProfile("p", "1", tmp_path / "nope.rng", builtin_profile().rules)
    project = Project(source, bad_schema)
    project.generate_tei()
    with pytest.raises(SchemaError):
        project.validate_tei()
    assert project.state(A.TEI_VALIDATION) is S.ERROR
    with pytest.raises(StaleArtifactError):
        project.tei_report


def test_generation_error_marks_error(project, monkeypatch):
    project.generate_tei()
    project.validate_tei()

    def boom(*_):
        raise TEIGenerationError("x")

    monkeypatch.setattr("semquill.project.project.generate_tei", boom)
    with pytest.raises(TEIGenerationError):
        project.generate_tei()
    assert project.state(A.TEI) is S.ERROR
    assert project.state(A.TEI_VALIDATION) is S.STALE


def test_construct_with_existing_annotations(source):
    from semquill.domain.annotation import Annotation

    existing = [
        Annotation("ann-keep", Target("b1", 0, 12), "person", {"ref": "https://x.org/a"}, "person"),
        Annotation("ann-two", Target("b2", 0, 6), "place"),
    ]
    project = Project(source, builtin_profile(), existing)
    assert [a.id for a in project.annotations] == ["ann-keep", "ann-two"]
    assert project.annotation("ann-two").profile_rule_id == "place"
    assert project.state(A.ANNOTATIONS) is S.CURRENT
    assert project.state(A.TEI) is S.MISSING
    with pytest.raises(AnnotationError):
        Project(source, builtin_profile(), [Annotation("ann-x", Target("b1", 0, 3), "ghost")])


# --- mapping / RDF / provenance ---------------------------------------------

from rdflib import RDF, URIRef  # noqa: E402

from semquill.mapping.serialization import mapping_from_dict  # noqa: E402
from semquill.rdf.executor import MappingExecutionError  # noqa: E402


def person_mapping(cls="schema:Person"):
    return mapping_from_dict({
        "id": "m", "version": "1", "base": "https://example.org/id/",
        "namespaces": {"schema": "https://schema.org/", "crm": "http://www.cidoc-crm.org/cidoc-crm/"},
        "rules": [{"id": "person", "element": "persName",
                   "subject": {"source": "attribute", "attribute": "ref"},
                   "types": [cls],
                   "properties": [{"predicate": "schema:name", "source": "text"}]}],
    })


ADA = URIRef("https://example.org/id/ada")
DERIVED_RDF = (A.RDF, A.PROVENANCE)


@pytest.fixture
def mapped(project):
    ann = project.annotate(Target("b1", 0, 12), "person", {"ref": "#ada"})
    project.set_mapping(person_mapping())
    project.generate_tei()
    project.generate_rdf()
    return project, ann


def test_rdf_requires_current_tei_and_mapping(project):
    with pytest.raises(StaleArtifactError):
        project.generate_rdf()  # no TEI
    project.generate_tei()
    with pytest.raises(StaleArtifactError):
        project.generate_rdf()  # no mapping
    assert project.state(A.MAPPING) is S.MISSING
    with pytest.raises(StaleArtifactError):
        project.rdf
    with pytest.raises(StaleArtifactError):
        project.provenance


def test_rdf_and_provenance_current_after_generation(mapped):
    project, ann = mapped
    assert project.state(A.RDF) is S.CURRENT and project.state(A.PROVENANCE) is S.CURRENT
    assert (ADA, RDF.type, URIRef("https://schema.org/Person")) in project.rdf
    assert project.provenance.for_resource(ADA)[0].annotation_id == ann.id


def test_mapping_change_invalidates_rdf_not_tei(mapped):
    project, _ = mapped
    project.set_mapping(person_mapping("crm:E21_Person"))
    for a in DERIVED_RDF:
        assert project.state(a) is S.STALE
    assert project.state(A.TEI) is S.CURRENT
    with pytest.raises(StaleArtifactError):
        project.rdf
    with pytest.raises(StaleArtifactError):
        project.provenance
    project.generate_rdf()
    assert (ADA, RDF.type, URIRef("http://www.cidoc-crm.org/cidoc-crm/E21_Person")) in project.rdf


def test_annotation_change_invalidates_rdf_until_regenerated(mapped):
    project, ann = mapped
    project.modify_annotation(ann.id, properties={"ref": "#lovelace"})
    assert all(project.state(a) is S.STALE for a in (A.TEI, *DERIVED_RDF))
    with pytest.raises(StaleArtifactError):
        project.generate_rdf()  # TEI is stale
    project.generate_tei()
    for a in DERIVED_RDF:  # regenerated TEI does not make old RDF current
        assert project.state(a) is S.STALE
    with pytest.raises(StaleArtifactError):
        project.rdf
    project.generate_rdf()
    assert set(project.rdf.subjects()) == {URIRef("https://example.org/id/lovelace")}


def test_mapping_execution_error_marks_error(mapped):
    project, ann = mapped
    project.modify_annotation(ann.id, properties={})  # no @ref -> no subject
    project.generate_tei()
    with pytest.raises(MappingExecutionError):
        project.generate_rdf()
    assert project.state(A.RDF) is S.ERROR and project.state(A.PROVENANCE) is S.ERROR
    with pytest.raises(StaleArtifactError):
        project.rdf


def test_project_with_initial_mapping(source):
    project = Project(source, builtin_profile(), mapping=person_mapping())
    assert project.mapping == person_mapping()
    assert project.state(A.MAPPING) is S.CURRENT
    with pytest.raises(TypeError):
        project.set_mapping({"id": "m"})


def test_locate_trace_targets(source):
    from semquill.validation.result import TraceTarget

    project = Project(source, builtin_profile())
    ann = project.annotate(Target("b1", 0, 12), "person")
    recorded = Target("b2", 0, 6)
    assert project.locate(TraceTarget("annotation", "ann-x", source_target=recorded)) == recorded
    assert project.locate(TraceTarget("annotation", ann.id)) == ann.target
    assert project.locate(TraceTarget("block", "b2")) == Target("b2", 0, len(source.block("b2").text))
    assert project.locate(TraceTarget("tei_node", "b1")) == Target("b1", 0, len(source.block("b1").text))
    assert project.locate(TraceTarget("annotation", "ann-deleted")) is None
    assert project.locate(TraceTarget("tei_node", "ann-gone")) is None
