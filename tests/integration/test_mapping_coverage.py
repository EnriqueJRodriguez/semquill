"""Mapping coverage report: what the mapping did with each annotation."""

import json
from pathlib import Path

import pytest

from semquill.domain.annotation import Target
from semquill.importers.txt import import_txt
from semquill.mapping.serialization import load_mapping, mapping_from_dict
from semquill.profiles.loader import load_profile
from semquill.project import workflow as wf
from semquill.project.project import Project
from semquill.rdf.coverage import NO_OUTPUT, NO_RULE, TRANSFORMED, mapping_coverage
from semquill.rdf.executor import MappingExecutionError

PUB = Path(__file__).resolve().parents[2] / "examples" / "publications"


def span(p, text, block=0, occurrence=0):
    b = p.source.blocks[block]
    start = -1
    for _ in range(occurrence + 1):
        start = b.text.index(text, start + 1)
    return Target(b.id, start, start + len(text))


@pytest.fixture
def project():
    p = Project(import_txt(PUB / "source" / "publications.txt"),
                load_profile(PUB.parents[1] / "configurations" / "publications" / "profile.json"))
    roles, policy = wf.classify(p.profile), wf.policy_for(p.profile)

    def entity(text, type_, block=0):
        props = wf.complete_identity(type_, {}, p.annotations, roles, policy)
        return p.annotate(span(p, text, block), type_, props)

    ada = entity("Ada Fernández", "researcher")
    article = entity("article Linked charters (2021)", "publication")
    p.annotate(span(p, "Linked charters"), "title", {"ref": article.properties["ref"]})
    p.annotate(span(p, "2021"), "year", {"ref": article.properties["ref"]})
    p.annotate(span(p, "Ada Fernández, researcher at the University of Valladolid, is the "
                       "author of the article Linked charters (2021)"),
               "author-of", {"ref": ada.properties["ref"], "corresp": f"#{article.id}"})
    p.annotate(span(p, "12 May 2023", 1), "date-expression", {"when": "2023-05-12"})
    return p


def test_coverage_counts_transformed_and_unmapped_annotations(project):
    data = json.loads((PUB / "mapping" / "mapping.json").read_text(encoding="utf-8"))
    data["rules"] = [r for r in data["rules"] if r["id"] != "year"]  # leave one type unmapped
    project.set_mapping(mapping_from_dict(data))
    tei = project.generate_tei()
    result = project.generate_rdf()
    report = mapping_coverage(tei, project.mapping, result)
    status = {project.annotation(i.annotation_id).type: i.status for i in report.items}
    assert status == {"researcher": TRANSFORMED, "publication": TRANSFORMED,
                      "title": TRANSFORMED, "author-of": TRANSFORMED,
                      "year": NO_RULE, "date-expression": NO_RULE}
    assert report.triples == len(result.graph) == report.traced_triples
    assert "2 without mapping rule" in report.summary()
    # unmapped annotations stay in the project and the TEI
    assert any(a.type == "year" for a in project.annotations)
    assert tei.node_for_annotation(next(a.id for a in project.annotations
                                        if a.type == "year")) is not None


def test_selected_annotation_without_output_and_unresolved_reference(project):
    project.set_mapping(load_mapping(PUB / "mapping" / "mapping.json"))
    article = next(a for a in project.annotations if a.type == "publication")
    project.delete_annotation(article.id)  # the relation now points to nothing
    for a in project.annotations:  # and the title has lost its owner
        if a.type == "title":
            project.modify_annotation(a.id, properties={})
    tei = project.generate_tei()
    with pytest.raises(MappingExecutionError) as error:
        project.generate_rdf()
    report = mapping_coverage(tei, project.mapping, None, str(error.value))
    unresolved = report.unresolved
    assert [project.annotation(i.annotation_id).type for i in unresolved] == ["author-of"]
    assert unresolved[0].unresolved == (f"#{article.id}",)
    assert "RDF could not be generated" in report.summary()
    title = next(i for i in report.items if project.annotation(i.annotation_id).type == "title")
    assert title.rules == ("title",) and title.status == NO_OUTPUT
