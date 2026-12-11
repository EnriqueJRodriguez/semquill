"""Generic annotation scenarios through the core API (the GUI runs them in tests/gui).

A. Without RDF mapping: profile → entities, property, relation → identifier edited →
   save → reopen → TEI → Relax NG; TEI conserves every association.
B. Same project, mapping loaded afterwards (annotations untouched): RDF classes,
   predicates, values, relations, IRIs; provenance of every triple; strict SHACL;
   coverage (annotations without rule identified).
C. MCKG D93, reference-guided: the target triples are taken from D93.ttl from the
   start (person, place, given and family name, residence, and the compensation
   event with its transferor: more than one triple per annotation via the mapping).
D. The synthetic publications profile: the same flow with another profile and
   mapping (schema.org), with no MCKG name, CIDOC CRM term or D93 predicate.
"""

import re
from pathlib import Path

import pytest
from rdflib import RDF, Graph, Literal, Namespace, URIRef

from semquill.domain.annotation import Target
from semquill.importers.txt import import_txt
from semquill.mapping.serialization import load_mapping
from semquill.profiles.package import read_package
from semquill.project import workflow as wf
from semquill.project.persistence import open_project, save_project
from semquill.project.project import Project
from semquill.rdf.coverage import NO_RULE, TRANSFORMED, mapping_coverage
from semquill.validation.shapes import load_shapes

ROOT = Path(__file__).resolve().parents[2]
MCKG = ROOT / "evaluation" / "reference-materials"
PUB = ROOT / "examples" / "publications"
MCKG_ZIP = ROOT / "tests" / "fixtures" / "mckg" / "categorised" / "mckg-categorised-profile.zip"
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


def create(p, text, type_, props=None, block=0, occurrence=0, target=None):
    """What the GUI does: check the model restrictions, complete the identifier, annotate."""
    roles = wf.classify(p.profile)
    props = wf.complete_identity(type_, props or {}, p.annotations, roles,
                                 wf.policy_for(p.profile))
    target = target or span(p, text, block, occurrence)
    errors = [i for i in wf.check_new(type_, props, target, p.annotations, p.source, roles)
              if i.severity == wf.ERROR]
    assert errors == [], errors
    return p.annotate(target, type_, props)


@pytest.fixture(scope="module")
def d93_saved(tmp_path_factory):
    """Scenario A (no mapping), up to save."""
    p = Project(import_txt(MCKG / "D93.txt"), read_package(MCKG_ZIP))
    assert p.mapping is None
    person = create(p, "Alffonso Ferrándiz", "person")
    place = create(p, "Fueio", "place")
    assert (person.properties["ref"], place.properties["ref"]) == ("#person-1", "#place-1")
    create(p, "Alffonso", "given-name", {"ref": "#person-1"})
    create(p, "Ferrándiz", "family-name", {"ref": "#person-1"})
    roles = wf.classify(p.profile)
    evidence = wf.evidence_span([person], place, p.annotations)
    create(p, "", "residence", {"ref": "#person-1", "corresp": f"#{place.id}"},
           target=evidence)
    compensation = create(p, "dovos", "compensation")
    create(p, "E yo por esta razón dovos", "transferor",
           {"ref": compensation.properties["ref"], "corresp": f"#{person.id}"})
    # the identifiers the reference graph uses (reference-guided)
    wf.rename_entity(p, "#person-1", "#D93P157")
    wf.rename_entity(p, "#place-1", "#Fuejo")
    wf.rename_entity(p, "#compensation-1", "#D93")
    assert wf.check_integrity(p.annotations, p.source, roles) == []
    directory = tmp_path_factory.mktemp("generic") / "d93"
    save_project(p, directory)
    return directory


def test_a_without_mapping_reopen_generate_and_validate_tei(d93_saved):
    p = open_project(d93_saved)  # "close" = a new Project object from disk
    assert p.mapping is None and p.profile.id == "mckg-categorised"
    roles = wf.classify(p.profile)
    ents = wf.entities(p.annotations, p.source, roles)
    assert {(e.identity, e.annotation_type) for e in ents} == {
        ("#D93P157", "person"), ("#Fuejo", "place"), ("#D93", "compensation")}
    tei = p.generate_tei()
    assert p.validate_tei().conforms
    result = wf.tei_conservation(p, tei)
    assert result.conserved and result.counts["relations"] == 2
    # the preview says what to do, without alarming warnings
    pv = wf.preview(p, "residence", {}, None)
    assert pv.messages == (wf.NO_MAPPING_MESSAGE,)


def test_b_and_c_mapping_loaded_afterwards_gives_reference_rdf(d93_saved):
    p = open_project(d93_saved)
    before = p.annotations
    p.set_mapping(load_mapping(D93_MAPPING))
    assert p.annotations == before  # nothing rebuilt
    tei = p.generate_tei()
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
    assert set(graph) == expected
    reference = Graph().parse(MCKG / "D93.ttl")
    assert all(t in reference for t in graph)  # every triple is a D93.ttl triple
    # more than one triple from one annotation (the compensation event)
    compensation = next(a for a in p.annotations if a.type == "compensation")
    from_event = [r for r in result.provenance.triple_records()
                  if r.annotation_id == compensation.id]
    assert len({r.triple for r in from_event}) == 2
    # traceability: every triple → rule → TEI node → annotation → source span
    for triple in graph:
        records = result.provenance.for_triple(triple)
        assert records and all(r.annotation_id and r.source_target for r in records)
    # SHACL (strict MCKG source profile)
    # SHACL (strict MCKG source profile): the person and the place conform; the
    # compensation event is only partly annotated in this scenario, so SHACL reports
    # exactly what it lacks, traced back to the event's annotation
    p.set_shapes(load_shapes(STRICT))
    report = p.validate_shacl()
    assert not report.conforms
    assert {r.focus_node for r in report.results} == {EX.D93}
    assert {r.result_path for r in report.results} == {
        CRM.P14_carried_out_by, CRM.P22_transferred_title_to, CRM.P24_transferred_title_of,
        CRM.P2_has_type, CRM["P4_has_time-span"]}
    assert all(compensation.id in {t.tei_node_id for t in r.trace_targets}
               for r in report.results)
    coverage = mapping_coverage(tei, p.mapping, result)
    assert {i.status for i in coverage.items} == {TRANSFORMED}
    assert coverage.traced_triples == coverage.triples == 9


def test_d_independent_profile_through_the_same_core(tmp_path):
    p = Project(import_txt(PUB / "source" / "publications.txt"),
                read_package(PUB / "profile" / "publications-profile.zip"))
    roles = wf.classify(p.profile)
    assert {r.kind for r in roles.values()} == {wf.ENTITY, wf.PROPERTY, wf.RELATION, wf.MARKUP}
    ada = create(p, "Ada Fernández", "researcher")
    uva = create(p, "University of Valladolid", "institution")
    first = create(p, "article Linked charters (2021)", "publication")
    second = create(p, "Charters as data (2023)", "publication", block=1)
    again = create(p, "Linked charters (2021)", "publication",
                   {"ref": first.properties["ref"]}, block=1)  # a second mention
    for article, title, year, block in ((first, "Linked charters", "2021", 0),
                                        (second, "Charters as data", "2023", 1)):
        create(p, title, "title", {"ref": article.properties["ref"]}, block=block)
        create(p, year, "year", {"ref": article.properties["ref"]}, block=block)
    create(p, "Ada Fernández, researcher at the University of Valladolid", "affiliated-with",
           {"ref": ada.properties["ref"], "corresp": f"#{uva.id}"})
    create(p, "Ada Fernández, researcher at the University of Valladolid, is the author of "
              "the article Linked charters (2021)", "author-of",
           {"ref": ada.properties["ref"], "corresp": f"#{first.id}"})
    # evidence separate from the subject: "Her second article" does not name Ada
    create(p, "Her second article", "author-of",
           {"ref": ada.properties["ref"], "corresp": f"#{second.id}"}, block=1)
    create(p, "Charters as data (2023), cites the article Linked charters (2021)", "cites",
           {"ref": second.properties["ref"], "corresp": f"#{again.id}"}, block=1)
    create(p, "12 May 2023", "date-expression", {"when": "2023-05-12"}, block=1)
    # restrictions come from this profile: a researcher cannot have a year
    bad = wf.check_new("year", {"ref": ada.properties["ref"]}, span(p, "2023", 1), p.annotations,
                       p.source, roles)
    assert any("accepts only Publication as owner" in i.message for i in bad)
    assert wf.check_integrity(p.annotations, p.source, roles) == []
    save_project(p, tmp_path / "pub")
    p = open_project(tmp_path / "pub")
    tei = p.generate_tei()
    assert p.validate_tei().conforms and wf.tei_conservation(p, tei).conserved
    p.set_mapping(load_mapping(PUB / "mapping" / "mapping.json"))
    result = p.generate_rdf()
    g = result.graph
    base = "https://publications.example/"
    ada_iri, a1, a2 = (URIRef(base + x) for x in ("researcher-1", "publication-1",
                                                   "publication-2"))
    assert (a1, SCHEMA.author, ada_iri) in g and (a2, SCHEMA.author, ada_iri) in g  # inverse
    assert (a2, SCHEMA.citation, a1) in g
    assert (a1, SCHEMA.datePublished, Literal("2021", datatype=URIRef(
        "http://www.w3.org/2001/XMLSchema#gYear"))) in g
    assert (ada_iri, SCHEMA.affiliation, URIRef(base + "institution-1")) in g
    p.set_shapes(load_shapes(PUB / "shapes" / "shapes.ttl"))
    assert p.validate_shacl().conforms
    coverage = mapping_coverage(p.tei, p.mapping, result)
    unmapped = {p.annotation(i.annotation_id).type for i in coverage.with_status(NO_RULE)}
    assert unmapped == {"date-expression"}  # text markup produces no RDF


def test_core_contains_no_domain_specific_semantics():
    """The categories, restrictions and predicates live in profiles and mappings."""
    pattern = re.compile(r"mckg|cidoc|crm:|\bD93|\bD77|E21_|E53_|schema\.org|Alffonso",
                         re.IGNORECASE)
    hits = []
    for path in (ROOT / "src" / "semquill").rglob("*.py"):
        if "gui" in path.parts:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if pattern.search(line):
                hits.append(f"{path.relative_to(ROOT)}:{number}: {line.strip()}")
    assert hits == [], "\n".join(hits)
