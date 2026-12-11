"""Configurable semantic mapping.

The same source/annotations/TEI become different RDF models by changing only
the declarative mapping (two JSON data files); no source, annotation, TEI or
code changes. Provenance links the generated RDF back to TEI, annotation and
source.
"""

import shutil
from pathlib import Path

from lxml import etree
from rdflib import RDF, Graph, Literal, URIRef
from rdflib.compare import isomorphic

from semquill.domain.annotation import Target
from semquill.domain.artifacts import Artifact, ArtifactState
from semquill.importers.txt import import_txt
from semquill.mapping.serialization import load_mapping
from semquill.profiles.loader import builtin_profile
from semquill.project.project import Project
from semquill.rdf.export import to_turtle

DATA = Path(__file__).parent / "data"
SCHEMA = "https://schema.org/"
CRM = "http://www.cidoc-crm.org/cidoc-crm/"
LORCA = URIRef("https://example.org/id/lorca")
DALI = URIRef("https://example.org/id/dali")
NAME = "Federico García Lorca"


def spans(block, text):
    """Every occurrence of ``text`` in a block."""
    start, found = 0, []
    while (start := block.text.find(text, start)) != -1:
        found.append(Target(block.id, start, start + len(text)))
        start += len(text)
    return found


def test_configurable_semantic_mapping(tmp_path):
    original = tmp_path / "lorca.txt"
    shutil.copyfile(DATA / "lorca_letter.txt", original)
    raw = original.read_bytes()

    # Shared documentary layer: source -> annotations -> valid TEI.
    source = import_txt(original)
    project = Project(source, builtin_profile())
    title, body = source.blocks
    lorca_anns = [
        project.annotate(t, "person", {"ref": "#lorca"})
        for block in (title, body) for t in spans(block, NAME)
    ]
    dali = project.annotate(spans(body, "Salvador Dalí")[0], "person", {"ref": "#dali"})
    project.annotate(spans(body, "Granada")[0], "place")
    assert len(lorca_anns) == 2
    tei = project.generate_tei()
    assert project.validate_tei().conforms

    source_blocks = source.blocks
    annotations = project.annotations
    tei_c14n = etree.tostring(tei.tree, method="c14n")

    # --- Mapping A: persName -> schema:Person, text() -> schema:name -------
    mapping_a = load_mapping(DATA / "mapping_a.json")
    project.set_mapping(mapping_a)
    result_a = project.generate_rdf()
    graph_a = project.rdf
    assert isinstance(graph_a, Graph)
    assert (LORCA, RDF.type, URIRef(SCHEMA + "Person")) in graph_a
    assert (LORCA, URIRef(SCHEMA + "name"), Literal(NAME)) in graph_a
    assert (DALI, RDF.type, URIRef(SCHEMA + "Person")) in graph_a
    assert not list(graph_a.subjects(RDF.type, URIRef(CRM + "E21_Person")))

    # --- Mapping B: change only the declarative mapping -------------------
    mapping_b = load_mapping(DATA / "mapping_b.json")
    assert mapping_b != mapping_a
    project.set_mapping(mapping_b)
    assert project.state(Artifact.RDF) is ArtifactState.STALE
    assert project.state(Artifact.PROVENANCE) is ArtifactState.STALE
    assert project.state(Artifact.TEI) is ArtifactState.CURRENT  # TEI not regenerated
    result_b = project.generate_rdf()
    graph_b = project.rdf
    assert (LORCA, RDF.type, URIRef(CRM + "E21_Person")) in graph_b
    assert (DALI, RDF.type, URIRef(CRM + "E21_Person")) in graph_b
    assert (LORCA, RDF.type, URIRef(SCHEMA + "Person")) not in graph_b
    assert (LORCA, URIRef(SCHEMA + "name"), Literal(NAME)) in graph_b

    # The RDF model changed; everything upstream of the mapping did not.
    assert not isomorphic(graph_a, graph_b)
    assert project.tei is tei
    assert etree.tostring(project.tei.tree, method="c14n") == tei_c14n
    assert project.annotations == annotations
    assert source.blocks == source_blocks
    assert original.read_bytes() == raw

    # Both graphs are real RDF: Turtle export parses back to the same graph.
    for g in (graph_a, graph_b):
        assert isomorphic(g, Graph().parse(data=to_turtle(g), format="turtle"))

    # --- Provenance resolves RDF back to TEI, annotation and source --------
    for result in (result_a, result_b):
        prov = result.provenance
        resource_records = prov.for_resource(LORCA)
        # Two TEI nodes derive :lorca; both derivations are kept.
        assert {r.annotation_id for r in resource_records} == {a.id for a in lorca_anns}
        for rec in resource_records:
            assert rec.mapping_rule_id == "person"
            node = tei.node(rec.tei_node_id)  # RDF resource -> TEI node
            assert etree.QName(node).localname == "persName"
            ann = project.annotation(rec.annotation_id)  # TEI -> annotation
            assert tei.annotation_to_xml_id[ann.id] == rec.tei_node_id
            assert rec.source_target == ann.target  # annotation -> source span
            block = source.block(rec.source_target.block_id)
            assert block.text[rec.source_target.start:rec.source_target.end] == NAME

        type_triple = next(t for t in result.graph.triples((LORCA, RDF.type, None)))
        triple_records = prov.for_triple(type_triple)  # RDF triple -> TEI -> source
        assert {r.tei_node_id for r in triple_records} == {
            tei.annotation_to_xml_id[a.id] for a in lorca_anns
        }
        dali_rec = prov.for_resource(DALI)
        assert [r.annotation_id for r in dali_rec] == [dali.id]
        assert prov.rules_for_tei_node(tei.annotation_to_xml_id[dali.id]) == {"person"}
        assert set(result.graph) == set(prov.triples)
