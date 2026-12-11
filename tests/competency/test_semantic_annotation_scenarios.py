"""Semantic annotation scenarios through the core API (the GUI runs them in tests/gui).

1. D93 without mapping: person from a passage, given and family name from passages
   inside it, place, residence — identifiers generated, save, reopen.
2. A conceptual entity: the compensation event without a direct mention, related to
   annotated participants, its relation evidence in the text; save, reopen.
3. Export: TEI valid and conserving; the D93 mapping loaded afterwards; relevant
   triples compared with D93.ttl (reference-guided: identifiers renamed to the
   reference IRIs); SHACL; coverage and traceability.
4. Generalisation: the publications profile through the same operations.
5. Crossing passages: kept in the model, saved, reopened, written stand-off in TEI
   with anchors (or reported when the schema cannot), participating in RDF.
"""

import json
import re
from pathlib import Path

import pytest
from rdflib import RDF, Graph, Literal, Namespace, URIRef

from semquill.domain.annotation import Target
from semquill.importers.txt import import_txt
from semquill.mapping.serialization import load_mapping
from semquill.profiles.package import read_package
from semquill.project import semantic as sem
from semquill.project import workflow as wf
from semquill.project.persistence import open_project, save_project
from semquill.project.project import Project
from semquill.rdf.coverage import TRANSFORMED, mapping_coverage
from semquill.validation.shapes import load_shapes

ROOT = Path(__file__).resolve().parents[2]
MCKG = ROOT / "evaluation" / "reference-materials"
PUB = ROOT / "examples" / "publications"
SEMANTIC_ZIP = ROOT / "tests" / "fixtures" / "mckg" / "semantic" / "mckg-semantic-profile.zip"
CATEGORISED_ZIP = ROOT / "tests" / "fixtures" / "mckg" / "categorised" / "mckg-categorised-profile.zip"
D93_MAPPING = ROOT / "evaluation" / "d93" / "initial-project" / "mappings" / "mapping.json"
STRICT = ROOT / "configurations" / "mckg" / "shapes" / "mckg-source.strict.shacl.ttl"
EX = Namespace("http://example.org/")
CRM = Namespace("http://www.cidoc-crm.org/cidoc-crm/")
SCHEMA = Namespace("https://schema.org/")


def span(p, text, block=0, occurrence=0):
    b = p.source.blocks[block]
    start = -1
    for _ in range(occurrence + 1):
        start = b.text.index(text, start + 1)
    return Target(b.id, start, start + len(text))


def scenario_1(p):
    person = sem.create_entity(p, span(p, "Alffonso Ferrándiz"), "person")
    sem.add_property(p, person.key, "given-name", span(p, "Alffonso"))
    sem.add_property(p, person.key, "family-name", span(p, "Ferrándiz"))
    place = sem.create_entity(p, span(p, "Fueio"), "place")
    sem.create_relation(p, person.key, "residence", place.key)
    return person, place


def scenario_2(p, person):
    event = sem.create_entity_without_mention(p, "compensation", "Compensation (D93)")
    sem.create_relation(p, event.key, "transferor", person.key,
                        span(p, "E yo por esta razón dovos"))
    return event


@pytest.fixture(scope="module")
def d93(tmp_path_factory):
    p = Project(import_txt(MCKG / "D93.txt"), read_package(SEMANTIC_ZIP))
    person, place = scenario_1(p)
    event = scenario_2(p, person)
    directory = tmp_path_factory.mktemp("semantic") / "d93"
    save_project(p, directory)
    return directory


def test_1_d93_without_mapping(d93):
    meta = json.loads((d93 / "project.json").read_text(encoding="utf-8"))
    assert "mapping" not in meta  # no mapping was ever needed
    assert (meta["profile"]["id"], meta["profile"]["version"]) == ("mckg-categorised", "2")
    p = open_project(d93)
    m = sem.model(p)
    by_label = {e.label: e for e in m.entities}
    person, place = by_label["Alffonso Ferrándiz"], by_label["Fueio"]
    assert (person.identity, place.identity) == ("#person-1", "#place-1")  # generated
    props = {a.text for a in sem.assertions(p, wf.PROPERTY) if a.subject_key == person.key}
    assert props == {"Given name: Alffonso → Alffonso Ferrándiz",
                     "Family name: Ferrándiz → Alffonso Ferrándiz"}
    (residence,) = [a for a in sem.assertions(p, wf.RELATION) if a.type_label == "Residence (relation)"]
    assert residence.text == "Alffonso Ferrándiz → Residence (relation) → Fueio"
    assert residence.passage == "Alffonso Ferrándiz, morador en Fueio"  # evidence kept
    assert wf.check_integrity(p.annotations, p.source, m.roles, p.records) == []


def test_2_conceptual_entity_without_mention(d93):
    p = open_project(d93)
    m = sem.model(p)
    event = next(e for e in m.entities if e.annotation_type == "compensation")
    assert not event.has_mention and event.identity == "#compensation-1"
    assert all(a.type != "compensation" for a in p.annotations)  # no invented mention
    (record,) = p.records
    assert record.label == "Compensation (D93)"
    view = wf.overview(event, p.annotations, p.source, m.roles, list(m.entities))
    (transferor,) = view.outgoing
    assert transferor.text == "Compensation (D93) → Transferor (relation) → Alffonso Ferrándiz"
    assert transferor.passage == "E yo por esta razón dovos"
    # the profile controls the operation
    with pytest.raises(wf.WorkflowError, match="does not allow"):
        sem.create_entity_without_mention(p, "person", "Somebody")
    categorised = Project(p.source, read_package(CATEGORISED_ZIP))  # contract 1: no type allows it
    with pytest.raises(wf.WorkflowError, match="does not allow"):
        sem.create_entity_without_mention(categorised, "compensation", "x")


def test_3_export_tei_then_rdf_with_the_mapping_loaded_afterwards(d93):
    p = open_project(d93)
    # reference-guided: the identifiers the reference graph uses
    for old, new in (("#person-1", "#D93P157"), ("#place-1", "#Fuejo"),
                     ("#compensation-1", "#D93")):
        wf.rename_entity(p, old, new)
    report = sem.tei_export_report(p)
    assert report.representable and len(report.register) == 1
    tei = p.generate_tei()
    assert p.validate_tei().conforms
    assert wf.tei_conservation(p, tei).conserved
    before = (p.annotations, p.records)
    p.set_mapping(load_mapping(D93_MAPPING))
    assert (p.annotations, p.records) == before  # nothing rebuilt
    p.generate_tei()
    result = p.generate_rdf()
    graph = result.graph
    expected = {
        (EX.D93P157, RDF.type, CRM.E21_Person),
        (EX.D93P157, EX.givenName, Literal("Alffonso")),
        (EX.D93P157, EX.familyName, Literal("Ferrándiz")),
        (EX.D93P157, EX.residence, EX.Fuejo),
        (EX.Fuejo, RDF.type, CRM.E53_Place),
        (EX.Fuejo, CRM.P1_is_identified_by, Literal("Fueio")),
        (EX.D93, RDF.type, CRM.E8_Acquisition),
        (EX.D93, CRM.P2_has_type, EX.Compensation),
        (EX.D93, CRM.P23_transferred_title_from, EX.D93P157),
    }
    assert set(graph) == expected  # the same triples as generic scenario C
    reference = Graph().parse(MCKG / "D93.ttl")
    assert all(t in reference for t in graph)
    # traceability: the event's triples come from its register entry (no passage);
    # every other triple has a passage of the source
    (entry,) = p.records
    for triple in graph:
        records = result.provenance.for_triple(triple)
        assert records
        for r in records:
            if r.tei_node_id == entry.id:
                assert r.source_target is None and r.annotation_id is None
            else:
                assert r.annotation_id and r.source_target
    origins = sem.triple_origins(p, (EX.D93, CRM.P23_transferred_title_from, EX.D93P157))
    assert [o.evidence for o in origins] == ["E yo por esta razón dovos"]
    p.set_shapes(load_shapes(STRICT))
    shacl = p.validate_shacl()
    assert {r.focus_node for r in shacl.results} == {EX.D93}  # only the partial event
    coverage = mapping_coverage(p.tei, p.mapping, result)
    assert {i.status for i in coverage.items} == {TRANSFORMED}
    assert [i.register for i in coverage.items].count(True) == 1


def test_4_publications_profile_through_the_same_operations(tmp_path):
    p = Project(import_txt(PUB / "source" / "publications.txt"),
                read_package(PUB / "profile" / "publications-profile.zip"))
    ada = sem.create_entity(p, span(p, "Ada Fernández"), "researcher")
    first = sem.create_entity(p, span(p, "article Linked charters (2021)"), "publication")
    sem.add_mention(p, first.key, span(p, "Linked charters (2021)", block=1))
    second = sem.create_entity(p, span(p, "Charters as data (2023)", block=1), "publication")
    sem.add_property(p, first.key, "title", span(p, "Linked charters"))
    sem.add_property(p, first.key, "year", span(p, "2021"))
    sem.add_property(p, second.key, "title", span(p, "Charters as data", block=1))
    sem.add_property(p, second.key, "year", span(p, "2023", block=1))
    with pytest.raises(wf.WorkflowError, match="accepts only Publication"):
        sem.add_property(p, ada.key, "year", span(p, "2023", block=1))
    sem.create_relation(p, ada.key, "author-of", first.key)  # passage naming both
    sem.create_relation(p, ada.key, "author-of", second.key,
                        span(p, "Her second article", block=1))
    save_project(p, tmp_path / "pub")
    p = open_project(tmp_path / "pub")
    tei = p.generate_tei()
    assert p.validate_tei().conforms and wf.tei_conservation(p, tei).conserved
    p.set_mapping(load_mapping(PUB / "mapping" / "mapping.json"))
    g = p.generate_rdf().graph
    base = "https://publications.example/"
    ada_iri, a1, a2 = (URIRef(base + x) for x in ("researcher-1", "publication-1",
                                                   "publication-2"))
    assert (a1, SCHEMA.author, ada_iri) in g and (a2, SCHEMA.author, ada_iri) in g
    assert (a2, SCHEMA.headline, Literal("Charters as data")) in g
    p.set_shapes(load_shapes(PUB / "shapes" / "shapes.ttl"))
    assert p.validate_shacl().conforms


def test_5_crossing_passages_are_kept_exported_and_reported(tmp_path):
    p = Project(import_txt(MCKG / "D93.txt"), read_package(SEMANTIC_ZIP))
    person, place = scenario_1(p)
    # a family-name passage crossing the person's mention (not nestable inline)
    text = p.source.blocks[0].text
    start = text.index("Ferrándiz")
    crossing = Target(p.source.blocks[0].id, start, start + len("Ferrándiz, morador"))
    created = sem.add_property(p, person.key, "nickname", crossing)
    assert p.crossing() and created.id in {i for pair in p.crossing() for i in pair}
    save_project(p, tmp_path / "x")
    assert json.loads((tmp_path / "x" / "project.json").read_text())[
        "project_format_version"] == 2
    p = open_project(tmp_path / "x")
    a = p.annotation(created.id)
    assert a.target == crossing and a.annotated_text(p.source) == "Ferrándiz, morador"
    report = sem.tei_export_report(p)
    assert report.overlapping and report.representable
    tei = p.generate_tei()
    assert p.validate_tei().conforms and wf.tei_conservation(p, tei).conserved
    assert set(tei.overlapping) <= {x.id for x in p.annotations}
    p.set_mapping(load_mapping(D93_MAPPING))
    p.generate_tei()
    result = p.generate_rdf()
    records = [r for r in result.provenance.triple_records() if r.annotation_id
               in set(tei.overlapping)]
    assert records and all(r.source_target is not None for r in records)
    # with the categorised profile (schema without stand-off lists) the limitation is reported
    old = Project(p.source, read_package(CATEGORISED_ZIP), p.annotations)
    report = sem.tei_export_report(old)
    assert report.overlapping and not report.representable
    assert any("does not accept" in line for line in report.lines())
    tei = old.generate_tei()
    assert wf.tei_conservation(old, tei).conserved  # nothing silently dropped …
    assert not old.validate_tei().conforms  # … and the schema says it cannot hold it


MCKG_TYPE_IDS = ("given-name", "family-name", "nickname", "residence", "has-occupation",
                 "holds-office", "jurisdiction", "spouse", "father", "mother", "employer",
                 "died", "death-before", "seller", "buyers", "witnesses", "sales-price",
                 "dated", "transferred", "has-currency", "transferor", "acquirer",
                 "compensation", "sale", "site", "price", "currency", "death",
                 "transaction-type", "participant-role", "office")


def test_no_mckg_type_name_in_core_or_gui():
    """Generalisation guard: no condition on MCKG type names anywhere in the code."""
    pattern = re.compile(r"""["'](%s)["']""" % "|".join(map(re.escape, MCKG_TYPE_IDS)))
    words = re.compile(r"mckg|cidoc|crm:|\bD93|\bD77|Alffonso", re.IGNORECASE)
    hits = []
    for path in (ROOT / "src" / "semquill").rglob("*.py"):
        if path.name == "selftest.py":
            continue  # installation check: data of the bundled examples, not app logic
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if pattern.search(line) or words.search(line):
                hits.append(f"{path.relative_to(ROOT)}:{number}: {line.strip()}")
    assert hits == [], "\n".join(hits)
