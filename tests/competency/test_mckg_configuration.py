"""Enriched MCKG profile (version 4) and mapping (configurations/mckg/mapping.json): kinship,
prosopographic properties and work location, added only through declarative resources
(profile, mapping, shapes, example). Core, headless."""

import json
from pathlib import Path

import pytest
from rdflib import Graph, URIRef
from rdflib.namespace import SH
from rdflib.compare import isomorphic

from semquill.domain.annotation import Target
from semquill.mapping.serialization import load_mapping
from semquill.profiles.package import read_package
from semquill.project import semantic as sem
from semquill.project import workflow as wf
from semquill.project.persistence import open_project, save_project
from semquill.provenance.trace import traceability
from semquill.validation.shapes import load_shapes

ROOT = Path(__file__).resolve().parents[2]
PROFILE = ROOT / "configurations" / "mckg" / "mckg-profile.zip"
MAPPING = ROOT / "configurations" / "mckg" / "mapping.json"
SYN = ROOT / "examples" / "prosopography"
EX = "http://example.org/"
WDT = "http://medievalcharterskg.wikibase.cloud/prop/direct/"
CRM = "http://www.cidoc-crm.org/cidoc-crm/"

NEW_RELATIONS = {"child": ("person", "person"), "sibling": ("person", "person"),
                 "relative": ("person", "person"), "works-in": ("person", "place")}
NEW_PROPERTIES = ("title", "regnal-ordinal")


@pytest.fixture(scope="module")
def profile():
    return read_package(PROFILE)


@pytest.fixture
def synthetic():
    return open_project(SYN / "project")


def test_profile_offers_the_new_kinship_prosopographic_and_location_types(profile):
    roles = wf.classify(profile)
    for type_, (subject, obj) in NEW_RELATIONS.items():
        role = roles[type_]
        assert role.kind == wf.RELATION and role.allowed == (subject,)
        assert role.objects == (obj,) and not role.reflexive and role.max_objects is None
    for type_ in NEW_PROPERTIES:
        assert roles[type_].kind == wf.PROPERTY and roles[type_].allowed == ("person",)
    # kinship already present: one father, one mother per relation; spouse unchanged
    assert roles["father"].max_objects == roles["mother"].max_objects == 1
    assert roles["spouse"].objects == ("person",) and roles["spouse"].max_objects is None
    # no entity types for kinship roles
    entities = {t for t, r in roles.items() if r.kind == wf.ENTITY}
    assert not entities & {"father", "mother", "child", "sibling", "spouse", "relative"}
    assert profile.version == "5"


@pytest.mark.parametrize("earlier", ["categorised/mckg-categorised-profile.zip",
                                     "semantic/mckg-semantic-profile.zip"])
def test_profile_v4_keeps_every_earlier_type(profile, earlier):
    old = read_package(ROOT / "tests" / "fixtures" / "mckg" / earlier)
    for rule in old.rules:
        new = profile.rule_for_type(rule.annotation_type)
        assert (new.element, new.construction, new.fixed_attributes) == (
            rule.element, rule.construction, rule.fixed_attributes)


def test_every_semantic_type_has_a_documented_mapping_rule(profile):
    mapping = json.loads(MAPPING.read_text(encoding="utf-8"))
    by_type = {r["match"]["equals"] for r in mapping["rules"]
               if r.get("match", {}).get("attribute") == "type"}
    by_element = {r["element"] for r in mapping["rules"] if "match" not in r}
    # elements read from inside another element (e.g. num/@value inside a price)
    contained = {p["contained"] for r in mapping["rules"] for p in r["properties"]
                 if "contained" in p}
    unmapped = [r.annotation_type for r in profile.rules
                if r.annotation_type not in by_type and r.element not in by_element | contained]
    assert unmapped == []
    readme = (ROOT / "docs" / "mckg-resources.md").read_text(encoding="utf-8")
    for type_ in [*NEW_RELATIONS, *NEW_PROPERTIES]:
        assert f"`{type_}`" in readme, type_


def test_mapping_invents_no_crm_property_and_generates_no_inverse():
    mapping = json.loads(MAPPING.read_text(encoding="utf-8"))
    initial = json.loads((ROOT / "evaluation" / "d93" / "initial-project" / "mappings" / "mapping.json").read_text(
        encoding="utf-8"))

    def predicates(m):
        return {p["predicate"] for r in m["rules"] for p in r["properties"]}

    crm = {p for p in predicates(mapping) if p.startswith("crm:")}
    # every CRM predicate is a path of the strict source-RDF shapes or of the initial mapping
    shapes = Graph().parse(ROOT / "configurations" / "mckg" / "shapes" / "mckg-source.strict.shacl.ttl")
    strict = {shapes.namespace_manager.normalizeUri(o) for o in shapes.objects(None, SH.path)}
    # ... or it is the MCKG source-RDF predicate of the notary used by the reference graphs
    # (a role-qualified participation, turned into a qualified wdt:P14 statement at Wikibase
    # ingestion; researcher clarification)
    notary = "crm:P14_carried_out_byPQ14.1-Notary"
    reference = {p.n3(shapes.namespace_manager) for name in ("D77", "D93")
                 for p in Graph().parse(ROOT / "evaluation" / "reference-materials" / f"{name}.ttl").predicates()}
    assert notary in {r.replace("<http://www.cidoc-crm.org/cidoc-crm/", "crm:").rstrip(">")
                      for r in reference}
    assert crm <= predicates(initial) | strict | {notary}
    assert crm - predicates(initial) == {"crm:P90_has_value", notary}
    wdt = {p for p in predicates(mapping) if p.startswith("wdt:")}
    assert wdt == {"wdt:P37", "wdt:P53", "wdt:P60", "wdt:P61", "wdt:P67"}  # MCKG Wikibase properties
    assert not any(p.get("inverse") for r in mapping["rules"] for p in r["properties"])
    load_mapping(MAPPING)


def test_synthetic_example_generates_the_expected_rdf(synthetic):
    p = synthetic
    roles = wf.classify(p.profile)
    assert wf.check_integrity(p.annotations, p.source, roles, p.records) == []
    tei = p.generate_tei()
    assert p.validate_tei().conforms and wf.tei_conservation(p, tei).conserved
    graph = p.generate_rdf().graph
    expected = Graph().parse(SYN / "reference" / "expected.ttl")
    assert isomorphic(graph, expected)
    assert p.validate_shacl().conforms
    trace = traceability(p.rdf, p.provenance)
    assert trace.complete and trace.total == len(graph)


def test_synthetic_rdf_states_only_what_was_annotated(synthetic):
    graph = synthetic.generate_tei() and synthetic.generate_rdf().graph

    def has(s, pred, o):
        return (URIRef(EX + s), URIRef(pred), URIRef(EX + o)) in graph

    assert has("SynP5", EX + "child", "SynP7")  # stated from the parent
    assert not has("SynP7", EX + "mother", "SynP5")  # no inverse
    assert has("SynP6", EX + "spouse", "SynP2") and not has("SynP2", EX + "spouse", "SynP6")
    assert has("SynP2", WDT + "P60", "SynP5") and not has("SynP5", WDT + "P60", "SynP2")
    assert has("SynP2", EX + "father", "SynP3") and not has("SynP3", EX + "child", "SynP2")
    assert has("SynP2", WDT + "P53", "Toro") and has("SynP2", EX + "residence", "Villanueva")
    assert not any(str(p).startswith(CRM + "P53") for p in graph.predicates())
    values = {str(o) for o in graph.objects(URIRef(EX + "SynP1"), None)}
    assert {"don", "Fernando", "quarto"} <= values  # as written, never interpreted


def test_each_new_triple_traces_to_its_annotation(synthetic):
    p = synthetic
    p.generate_tei()
    graph = p.generate_rdf().graph
    for pred, annotation in ((WDT + "P60", "syn-28"), (WDT + "P61", "syn-37"),
                             (EX + "child", "syn-38"), (WDT + "P53", "syn-13"),
                             (WDT + "P67", "syn-04"), (EX + "regnalOrdinal", "syn-06")):
        (triple,) = graph.triples((None, URIRef(pred), None))
        assert {r.annotation_id for r in p.provenance.for_triple(triple)} == {annotation}


def test_source_and_target_constraints_are_enforced(synthetic):
    p = synthetic
    m = sem.model(p)
    martin, sancha = m.entity_with_identity("#SynP2"), m.entity_with_identity("#SynP5")
    toro, ferrero = m.entity_with_identity("#Toro"), m.entity_with_identity("#SynOc1")
    between_persons = {r.annotation_type for r in sem.relation_types(m, martin, sancha)}
    assert {"child", "sibling", "relative", "spouse", "father", "mother"} <= between_persons
    assert "works-in" not in between_persons
    person_place = {r.annotation_type for r in sem.relation_types(m, martin, toro)}
    assert person_place == {"residence", "works-in"}
    assert not {"child", "sibling", "relative"} & {
        r.annotation_type for r in sem.relation_types(m, ferrero, None)}
    assert "sibling" not in {r.annotation_type for r in sem.relation_types(m, martin, martin)}
    props = {r.annotation_type for r in sem.property_types(m, martin)}
    assert {"given-name", "family-name", "nickname", "title", "regnal-ordinal"} <= props
    assert not {"title", "regnal-ordinal"} & {
        r.annotation_type for r in sem.property_types(m, toro)}

    evidence = Target("b2", 0, 8)
    def issues(type_, props):
        return [i for i in wf.check_new(type_, props, evidence, p.annotations, p.source,
                                        m.roles, p.records) if i.severity == "error"]
    assert issues("sibling", {"ref": "#SynP2", "corresp": "#syn-14"})  # object: a place
    assert issues("works-in", {"ref": "#SynP2", "corresp": "#syn-25"})  # object: a person
    assert issues("child", {"ref": "#Toro", "corresp": "#syn-34"})  # subject: a place
    assert issues("father", {"ref": "#SynP7", "corresp": "#syn-19 #syn-08"})  # two fathers
    assert issues("sibling", {"ref": "#SynP2", "corresp": "#syn-08"})  # himself
    assert not issues("sibling", {"ref": "#SynP5", "corresp": "#syn-08"})


def test_a_relation_created_by_the_researcher_persists_and_maps(synthetic, tmp_path):
    p = synthetic
    m = sem.model(p)
    pero, martin = m.entity_with_identity("#SynP3"), m.entity_with_identity("#SynP2")
    block = p.source.block("b2").text
    start = block.index("fijo de Pero Martínez")
    sem.create_relation(p, pero.key, "child", martin.key,
                        Target("b2", start, start + len("fijo de Pero Martínez")))
    save_project(p, tmp_path / "copy")
    q = open_project(tmp_path / "copy")
    assert len(q.annotations) == len(p.annotations)
    q.generate_tei()
    graph = q.generate_rdf().graph
    assert (URIRef(EX + "SynP3"), URIRef(EX + "child"), URIRef(EX + "SynP2")) in graph
    assert q.validate_shacl().conforms


def test_shacl_reports_a_second_title_and_traces_it(synthetic):
    p = synthetic
    block = p.source.block("b2").text
    s = block.index("rey")  # a second, different title for the king: maxCount 1
    extra = p.annotate(Target("b2", s, s + 3), "title", {"ref": "#SynP1"})
    p.generate_tei()
    p.generate_rdf()
    report = p.validate_shacl()
    assert not report.conforms
    (result,) = report.results
    assert str(result.result_path) == WDT + "P67"
    traced = {t.source_target for t in result.trace_targets}
    assert extra.target in traced


@pytest.mark.parametrize("case,removed", [
    ("d77", {("D77P154", EX + "spouse", "D77P103"), ("D77P223", EX + "child", "D77P224"),
             ("D77P538", EX + "child", "D77P224"), ("D77P595", EX + "child", "D77PB2")}),
    ("d93", {("D93P142", EX + "child", "D93P157"), ("D93P268", EX + "child", "D93P157"),
             ("D93P268", EX + "spouse", "D93P142"), ("D93PB1", EX + "child", "D93P133")}),
])
def test_d77_d93_with_the_enriched_resources(case, removed):
    """The base projects (evaluation/<case>/base-project) use
    profile v5 and the shared mapping. The kinship that the initial projects derived
    (inverse father/mother, symmetric spouse) is annotated explicitly on the same
    evidence passages, so their RDF is still the RDF of the initial projects; without those
    annotations the shared mapping gives exactly those triples fewer (no inference)."""
    base = ROOT / "evaluation" / case / "base-project"
    p = open_project(base)
    assert p.profile.version == "5"
    assert load_mapping(base / "mappings" / "mapping.json")         == load_mapping(MAPPING)
    assert wf.check_integrity(p.annotations, p.source, wf.classify(p.profile), p.records) == []
    p.generate_tei()
    result = p.generate_rdf()
    graph = result.graph
    name = case.upper()
    initial = open_project(ROOT / "evaluation" / case / "initial-project")  # with its own per-charter mapping
    initial.generate_tei()
    frozen = initial.generate_rdf().graph
    assert isomorphic(graph, frozen)
    stated = {(str(s)[len(EX):], str(pr), str(o)[len(EX):]): result.provenance.for_triple((s, pr, o))
              for s, pr, o in graph
              if (str(s)[len(EX):], str(pr), str(o)[len(EX):]) in removed}
    assert set(stated) == removed
    for records in stated.values():  # each from one annotated relation of the stated kind
        assert len(records) == 1 and records[0].annotation_id.startswith(f"ann-{case}-r")
    assert p.validate_shacl().conforms  # the enriched shapes of the project
    # the initial annotations alone: the derived triples are not produced
    bare_project = open_project(ROOT / "evaluation" / case / "initial-project")
    bare_project.set_profile(p.profile)
    bare_project.set_mapping(load_mapping(MAPPING))
    bare_project.generate_tei()
    bare = bare_project.generate_rdf().graph
    missing = {(str(s)[len(EX):], str(pr), str(o)[len(EX):]) for s, pr, o in set(frozen) - set(bare)}
    assert missing == removed and set(bare) <= set(frozen)
    bare_project.set_shapes(load_shapes(ROOT / "examples" / case / "shapes"
                               / "mckg-source.strict.shacl.ttl"))
    assert bare_project.validate_shacl().conforms
