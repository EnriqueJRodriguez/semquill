"""The Lorca letter fixture reproduces the alternative mappings and the validation-driven repair."""

import shutil
from pathlib import Path

from rdflib import RDF, URIRef

from semquill.domain.annotation import Target
from semquill.importers.txt import import_txt
from semquill.mapping.serialization import load_mapping
from semquill.profiles.loader import builtin_profile
from semquill.project.persistence import open_project, save_project
from semquill.project.project import Project
from semquill.validation.shapes import load_shapes

EXAMPLE = Path(__file__).parents[2] / "tests" / "fixtures" / "lorca-letter"
LORCA = URIRef("https://example.org/id/lorca")


def span(block, text):
    start = block.text.index(text)
    return Target(block.id, start, start + len(text))


def test_example_walkthrough(tmp_path):
    shutil.copyfile(EXAMPLE / "lorca.txt", tmp_path / "lorca.txt")
    source = import_txt(tmp_path / "lorca.txt")
    (sentence,) = source.blocks
    p = Project(source, builtin_profile())
    person = p.annotate(span(sentence, "Federico García Lorca"), "person", {"ref": "#lorca"})
    p.annotate(span(sentence, "Fuente Vaqueros"), "place")
    p.annotate(span(sentence, "1898"), "date", {"when": "1898"})
    p.generate_tei()
    assert p.validate_tei().conforms

    for name, cls in (("mapping-a-schema.json", "https://schema.org/Person"),
                      ("mapping-b-crm.json", "http://www.cidoc-crm.org/cidoc-crm/E21_Person")):
        p.set_mapping(load_mapping(EXAMPLE / name))
        p.generate_rdf()
        assert (LORCA, RDF.type, URIRef(cls)) in p.rdf

    p.set_mapping(load_mapping(EXAMPLE / "mapping-repair.json"))
    p.set_shapes(load_shapes(EXAMPLE / "shapes.ttl"))
    p.generate_rdf()
    report = p.validate_shacl()
    assert not report.conforms
    (result,) = report.results
    assert result.focus_node == LORCA
    assert p.locate(result.trace_target) == person.target

    p.modify_annotation(person.id, properties={"ref": "#lorca", "when": "1898"})
    p.generate_tei()
    p.generate_rdf()
    assert p.validate_shacl().conforms

    save_project(p, tmp_path / "project")
    reopened = open_project(tmp_path / "project")
    reopened.generate_tei()
    reopened.generate_rdf()
    assert reopened.validate_shacl().conforms
