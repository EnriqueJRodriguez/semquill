"""Traceability indicator over real exports: the ready D93 project, and a
project with an entity without mention (its triples are traceable through its
annotation and mapping rule, without textual evidence)."""

from pathlib import Path

from semquill.domain.annotation import Target
from semquill.importers.txt import import_txt
from semquill.mapping.serialization import load_mapping
from semquill.profiles.package import read_package
from semquill.project import semantic as sem
from semquill.project import workflow as wf
from semquill.project.persistence import open_project
from semquill.project.project import Project
from semquill.provenance.trace import traceability

ROOT = Path(__file__).parents[2]
D93 = ROOT / "examples" / "d93"


def span(p, text):
    b = p.source.blocks[0]
    start = b.text.index(text)
    return Target(b.id, start, start + len(text))


def test_ready_d93_project_is_completely_traceable():
    p = open_project(D93 / "project")
    p.generate_tei()
    graph = p.generate_rdf().graph
    t = traceability(graph, p.provenance)
    assert (t.total, t.traced, t.untraced, t.percent) == (108, 108, (), 100)  # D93 ready project = documentary coverage project


def test_entity_without_mention_is_not_penalised():
    p = Project(import_txt(D93 / "source" / "D93.txt"),
                read_package(D93 / "profile" / "mckg-profile.zip"))
    person = sem.create_entity(p, span(p, "Alffonso Ferrándiz"), "person")
    event = sem.create_entity_without_mention(p, "compensation", "Compensation (D93)")
    sem.create_relation(p, event.key, "transferor", person.key,
                        span(p, "E yo por esta razón dovos"))
    for old, new in (("#person-1", "#D93P157"), ("#compensation-1", "#D93")):
        wf.rename_entity(p, old, new)
    p.set_mapping(load_mapping(D93 / "mapping" / "mapping.json"))
    p.generate_tei()
    graph = p.generate_rdf().graph
    t = traceability(graph, p.provenance)
    assert t.complete and t.total == len(graph) > 0
    (entry,) = p.records
    without_evidence = [tr for tr in graph if any(
        o.tei_node_id == entry.id and o.evidence is None for o in sem.triple_origins(p, tr))]
    assert without_evidence  # e.g. the event's class: provenance, no passage
