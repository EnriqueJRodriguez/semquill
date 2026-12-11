"""Validation-driven repair.

    source -> TEI -> RDF -> SHACL violation -> focus node -> provenance -> TEI
    -> annotation -> highlighted source -> repair -> regenerate -> SHACL conforms

Executable form of the cross-layer scenario: a semantic constraint fails, its
documentary origin is recovered through provenance, the authoritative
annotation is repaired, and regenerating the downstream artifacts satisfies
the constraint. The RDF graph is never patched directly.

Interpretation used by this scenario's mapping: TEI ``persName/@when`` (TEI
att.datable) is mapped to ``schema:birthDate``.
"""

import shutil
from pathlib import Path

import pytest
from lxml import etree
from rdflib import Literal, URIRef
from rdflib.compare import isomorphic

from semquill.domain.annotation import Target
from semquill.domain.artifacts import Artifact, ArtifactState, StaleArtifactError
from semquill.importers.txt import import_txt
from semquill.mapping.serialization import load_mapping
from semquill.profiles.loader import builtin_profile
from semquill.project.project import Project
from semquill.rdf.executor import execute_mapping
from semquill.validation.result import Severity
from semquill.validation.shapes import load_shapes

DATA = Path(__file__).parent / "data"
SCHEMA = "https://schema.org/"
LORCA = URIRef("https://example.org/id/lorca")
BIRTH_DATE = URIRef(SCHEMA + "birthDate")
NAME = "Federico García Lorca"
MIN_COUNT = "http://www.w3.org/ns/shacl#MinCountConstraintComponent"


def span(block, text):
    start = block.text.index(text)
    return Target(block.id, start, start + len(text))


@pytest.fixture
def project(tmp_path):
    original = tmp_path / "lorca.txt"
    shutil.copyfile(DATA / "lorca_birth.txt", original)
    source = import_txt(original)
    (sentence,) = source.blocks
    p = Project(
        source,
        builtin_profile(),
        mapping=load_mapping(DATA / "birth_date_mapping.json"),
        shapes=load_shapes(DATA / "birth_date_shapes.ttl"),
    )
    p.annotate(span(sentence, NAME), "person", {"ref": "#lorca"})
    p.annotate(span(sentence, "Fuente Vaqueros"), "place")
    p.annotate(span(sentence, "1898"), "date", {"when": "1898"})
    return p


def regenerate(p: Project):
    p.generate_tei()
    assert p.validate_tei().conforms  # documentary layer stays valid throughout
    p.generate_rdf()
    return p.validate_shacl()


def test_validation_driven_repair(project):
    source = project.source
    source_blocks = source.blocks
    mapping, shapes = project.mapping, project.shapes
    person = next(a for a in project.annotations if a.type == "person")

    # --- Phase A: semantic validation failure -----------------------------
    report = regenerate(project)
    assert report.conforms is False
    (violation,) = report.results
    assert violation.focus_node == LORCA
    assert violation.result_path == BIRTH_DATE
    assert violation.severity is Severity.VIOLATION
    assert violation.constraint == MIN_COUNT
    assert violation.value is None  # missing property: there is no offending triple
    graph_before = project.rdf
    assert not list(graph_before.objects(LORCA, BIRTH_DATE))

    # --- Phase B: recover the documentary origin --------------------------
    trace = violation.trace_target  # unique origin
    assert trace is not None
    assert trace.via == "resource"  # resolved through ResourceProvenance
    tei_node = project.tei.node(trace.tei_node_id)  # focus node -> TEI node
    assert etree.QName(tei_node).localname == "persName"
    assert tei_node.get("ref") == "#lorca"
    assert trace.mapping_rule_id == "person"
    annotation = project.annotation(trace.id)  # TEI node -> annotation
    assert annotation == person
    assert project.tei.annotation_for_xml_id(trace.tei_node_id) == annotation.id
    passage = trace.source_target  # annotation -> source span to highlight
    assert passage == annotation.target
    block = source.block(passage.block_id)
    assert block.text[passage.start:passage.end] == NAME
    assert project.annotations_at(passage.block_id, passage.start) == [annotation]

    # --- Phase C: repair authoritative state, regenerate, conform ---------
    # The birth year is already attested in the source (the date annotation);
    # the repair records it on the person annotation that SHACL pointed to.
    year = next(a for a in project.annotations if a.type == "date").properties["when"]
    project.modify_annotation(annotation.id, properties={**annotation.properties, "when": year})
    for stale in (Artifact.TEI, Artifact.RDF, Artifact.PROVENANCE, Artifact.SHACL_VALIDATION):
        assert project.state(stale) is ArtifactState.STALE
    with pytest.raises(StaleArtifactError):
        project.shacl_report  # the old violation is no longer presented as current

    report = regenerate(project)
    assert report.conforms is True
    assert report.results == ()

    # The constraint is satisfied by regenerated output, not by patching RDF:
    graph_after = project.rdf
    expected = Literal("1898", datatype=URIRef("http://www.w3.org/2001/XMLSchema#gYear"))
    assert (LORCA, BIRTH_DATE, expected) in graph_after
    assert graph_after is not graph_before
    assert not list(graph_before.objects(LORCA, BIRTH_DATE))  # old graph untouched
    assert isomorphic(graph_after, execute_mapping(project.tei, mapping).graph)
    assert project.tei.node_for_annotation(annotation.id).get("when") == "1898"
    # ... and the new triple is itself traceable to the repaired annotation.
    (derivation,) = project.provenance.for_triple((LORCA, BIRTH_DATE, expected))
    assert derivation.annotation_id == annotation.id
    assert derivation.source_target == passage

    # Only the annotation changed: source, mapping and shapes are untouched.
    assert source.blocks == source_blocks
    assert project.mapping is mapping and project.shapes is shapes
    assert project.annotation(annotation.id).id == annotation.id
