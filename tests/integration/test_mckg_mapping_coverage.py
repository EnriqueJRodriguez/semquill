"""Coverage of the shared MCKG mapping (configurations/mckg/mapping.json) over every
semantic category of the MCKG profile (configurations/mckg/, version 4).

Each category is exercised on its own, through the whole chain
profile → annotation → TEI → mapping → RDF → traceability: one minimal project per
type, the TEI generated and validated, the mapping executed, and the expected triples
checked with the annotation that produced them. A rule that merely exists by name but
does not select the generated TEI fails here (coverage ``no-rule`` /
``selected-without-output``). Kinship and the other relations are checked in the
annotated direction only. Core, headless.

The bundled examples must carry this same mapping, byte for byte, so that a project
built from any of them maps every category (the cause of the "No mapping rule —
(child)" report was a D77/D93 copy of the per-charter mapping of the initial projects).
"""

from pathlib import Path

import pytest
from rdflib import RDF, Literal, URIRef
from rdflib.namespace import XSD

from semquill.domain.annotation import Annotation, Target
from semquill.importers.txt import import_txt
from semquill.mapping.serialization import load_mapping
from semquill.profiles.package import read_package
from semquill.project import workflow as wf
from semquill.project.project import Project
from semquill.provenance.trace import traceability
from semquill.rdf.coverage import TRANSFORMED, mapping_coverage

ROOT = Path(__file__).resolve().parents[2]
PROFILE = ROOT / "configurations" / "mckg" / "mckg-profile.zip"
MAPPING = ROOT / "configurations" / "mckg" / "mapping.json"
EX = "http://example.org/"
CRM = "http://www.cidoc-crm.org/cidoc-crm/"
WDT = "http://medievalcharterskg.wikibase.cloud/prop/direct/"

TEXT = "Sujeto Objeto Pasaje\n"
SUBJ, OBJ, PASSAGE = (0, 6), (7, 13), (14, 20)
S = URIRef(EX + "S")


def ex(name):
    return URIRef(EX + name)


def crm(name):
    return URIRef(CRM + name)


# Entities: rdf:type + the other triples of the entity rule(s). "O" = the linked object.
ENTITIES = {
    "person": [(RDF.type, crm("E21_Person"))],
    "place": [(RDF.type, crm("E53_Place")), (crm("P1_is_identified_by"), Literal("Sujeto"))],
    "occupation": [(RDF.type, ex("Occupation")),
                   (crm("P1_is_identified_by"), Literal("Sujeto"))],
    "office": [(RDF.type, ex("PublicOffice")),
               (crm("P1_is_identified_by"), Literal("Sujeto"))],
    "sale": [(RDF.type, crm("E96_Purchase")), (crm("P2_has_type"), ex("Sale"))],
    "compensation": [(RDF.type, crm("E8_Acquisition")),
                     (crm("P2_has_type"), ex("Compensation"))],
    "site": [(RDF.type, crm("E27_Site")),
             (crm("P53_has_former_or_current_location"), "O")],
    "price": [(RDF.type, crm("E97_Monetary_Amount"))],
    "group": [(RDF.type, crm("E74_Group"))],  # v5: MCKG E12 Group
    # v5: a seizure is an acquisition (MCKG E16) of type Seizure; a production is E18
    "seizure": [(RDF.type, crm("E8_Acquisition")), (crm("P2_has_type"), ex("Seizure"))],
    "production": [(RDF.type, crm("E12_Production"))],
    "document": [(RDF.type, crm("E31_Document"))],  # v5: MCKG E5 Document
    "currency": [(RDF.type, crm("E98_Currency"))],
    "death": [(RDF.type, crm("E69_Death"))],
    "transaction-type": [(RDF.type, crm("E55_Type"))],
    "participant-role": [(RDF.type, crm("E55_Type"))],
}

# Properties: owner --predicate--> the annotated text, as written.
PROPERTIES = {
    "given-name": URIRef(EX + "givenName"),
    "family-name": URIRef(EX + "familyName"),
    "nickname": URIRef(EX + "nickname"),
    "title": URIRef(WDT + "P67"),
    "regnal-ordinal": URIRef(EX + "regnalOrdinal"),
}

# Relations: subject --predicate--> object, in the annotated direction only.
RELATIONS = {
    "father": ex("father"), "mother": ex("mother"), "child": ex("child"),
    "spouse": ex("spouse"), "sibling": URIRef(WDT + "P60"),
    "relative": URIRef(WDT + "P61"), "employer": ex("employer"),
    "residence": ex("residence"), "works-in": URIRef(WDT + "P53"),
    "has-occupation": ex("occupation"), "holds-office": ex("position_held"),
    "jurisdiction": ex("applies_to_jurisdiction"),
    "died": crm("P100_died_in"), "death-before": crm("P183_ends_before_the_start_of"),
    "seller": crm("P23_transferred_title_from"), "buyers": crm("P22_transferred_title_to"),
    "transferor": crm("P23_transferred_title_from"),
    "acquirer": crm("P22_transferred_title_to"),
    "witnesses": crm("P14_carried_out_by"), "sales-price": crm("P179_had_sales_price"),
    "dated": crm("P4_has_time-span"), "transferred": crm("P24_transferred_title_of"),
    "has-currency": crm("P180_has_currency"),
    "carried-out-by": crm("P14_carried_out_by"),
    # MCKG source-RDF convention: the role in the predicate name, a qualified statement
    # (wdt:P14 qualified by wdt:P13 Notary) at Wikibase ingestion
    "notary": crm("P14_carried_out_byPQ14.1-Notary"),
    "produced": URIRef(WDT + "P37"),  # MCKG E18 Has produced (no CRM correspondence)
}
# Vocabulary entities get their label from the vocabulary-* rules.
VOCABULARY = {"transaction-type": ("#Sale", "Sale"),
              "participant-role": ("#Witness", "Witness"),
              "currency": ("#Maravedi", "Maravedí")}


@pytest.fixture(scope="module")
def profile():
    return read_package(PROFILE)


@pytest.fixture(scope="module")
def roles(profile):
    return wf.classify(profile)


@pytest.fixture(scope="module")
def source(tmp_path_factory):
    path = tmp_path_factory.mktemp("coverage") / "text.txt"
    path.write_text(TEXT, encoding="utf-8")
    return import_txt(path)


def entity(type_, id_, span, ref):
    props = {"when": "1300-01-01"} if type_ == "date" else {"ref": ref}
    return Annotation(id_, Target("b1", *span), type_, props)


def run(profile, source, annotations):
    project = Project(source, profile, annotations, load_mapping(MAPPING))
    assert wf.check_integrity(project.annotations, source, wf.classify(profile),
                              project.records) == []
    project.generate_tei()
    assert project.validate_tei().conforms
    result = project.generate_rdf()
    coverage = {c.annotation_id: c for c in mapping_coverage(project.tei, project.mapping,
                                                             result).items}
    trace = traceability(result.graph, result.provenance)
    assert trace.complete, trace
    return result, coverage


def origins(result, triple):
    return {r.annotation_id for r in result.provenance.for_triple(triple)}


def resource_of(result, annotation_id):
    found = {r.rdf_resource for r in result.provenance.resource_records()
             if r.annotation_id == annotation_id}
    assert len(found) == 1, found
    return found.pop()


def test_every_semantic_category_is_exercised(roles):
    transformable = {t for t, r in roles.items()
                     if r.kind in (wf.ENTITY, wf.PROPERTY, wf.RELATION)}
    covered = set(ENTITIES) | {"date"} | set(PROPERTIES) | set(RELATIONS)
    assert transformable == covered  # no category left without a per-type check
    assert len(transformable) == 48  # v5: + group, seizure, production, document,
    #                                      carried-out-by, notary, produced
    # v5: one text-markup type, the number, whose value the price rule reads (below)
    assert {t for t, r in roles.items() if r.kind == wf.MARKUP} == {"number"}
    assert len(roles) == 49


def test_number_inside_a_price_gives_its_value_traced_to_the_number(profile, source):
    annotations = [Annotation("a-price", Target("b1", SUBJ[0], OBJ[1]), "price", {"ref": "#S"}),
                   Annotation("a-num", Target("b1", *SUBJ), "number", {"value": "43"})]
    result, coverage = run(profile, source, annotations)
    triple = (ex("S"), crm("P90_has_value"), Literal("43", datatype=XSD.integer))
    assert triple in result.graph and origins(result, triple) == {"a-num"}
    assert coverage["a-num"].status == coverage["a-price"].status == TRANSFORMED
    assert coverage["a-num"].rules == ()  # no rule selects <num>; the price rule reads it


def test_regularised_forms_follow_the_model_cardinality(profile, source):
    """Occupations, offices and places keep the form as written and the regularised one
    (native label and label, both crm:P1 in the alignment); a name part has one value
    (at most one in the model): the regularised form when there is one, else the text."""
    annotations = [entity("occupation", "a-occ", SUBJ, "#O"),
                   Annotation("a-person", Target("b1", *OBJ), "person", {"ref": "#P"}),
                   Annotation("a-given", Target("b1", *OBJ), "given-name", {"ref": "#P"})]
    annotations = [Annotation(a.id, a.target, a.type, a.properties,
                              regularised={"a-occ": "Sujeto R", "a-given": "Objeto R"}.get(a.id))
                   for a in annotations]
    result, _ = run(profile, source, annotations)
    g = result.graph
    assert set(g.objects(ex("O"), crm("P1_is_identified_by"))) == {Literal("Sujeto"),
                                                                   Literal("Sujeto R")}
    assert set(g.objects(ex("P"), ex("givenName"))) == {Literal("Objeto R")}


@pytest.mark.parametrize("type_", sorted(ENTITIES) + ["date"])
def test_entity_category_is_mapped(profile, source, roles, type_):
    ref = VOCABULARY.get(type_, ("#S", None))[0]
    if type_ == "site":  # a site is linked to its place (@corresp)
        annotations = [Annotation("a-subj", Target("b1", *SUBJ), "site",
                                  {"ref": "#S", "corresp": "#a-obj"}),
                       entity("place", "a-obj", OBJ, "#O")]
    else:
        annotations = [entity(type_, "a-subj", SUBJ, ref)]
    result, coverage = run(profile, source, annotations)
    assert coverage["a-subj"].status == TRANSFORMED
    graph = result.graph
    if type_ == "date":
        node = resource_of(result, "a-subj")
        expected = [(RDF.type, crm("E52_Time-Span")),
                    (crm("P82_at_some_time_within"), Literal("1300-01-01", datatype=XSD.date))]
    else:
        node = ex(ref[1:])
        expected = list(ENTITIES[type_])
        if type_ in VOCABULARY:
            expected.append((crm("P1_is_identified_by"), Literal(VOCABULARY[type_][1])))
    for p, o in expected:
        o = ex("O") if o == "O" else o
        assert (node, p, o) in graph, (type_, p, o)
        assert "a-subj" in origins(result, (node, p, o))


@pytest.mark.parametrize("type_", sorted(PROPERTIES))
def test_property_category_is_mapped_as_written(profile, source, roles, type_):
    owner = roles[type_].allowed[0]
    result, coverage = run(profile, source, [
        entity(owner, "a-subj", SUBJ, "#S"),
        Annotation("a-prop", Target("b1", *PASSAGE), type_, {"ref": "#S"})])
    assert coverage["a-prop"].status == TRANSFORMED
    triple = (S, PROPERTIES[type_], Literal("Pasaje"))
    assert triple in result.graph
    assert origins(result, triple) == {"a-prop"}
    assert len(list(result.graph.objects(S, PROPERTIES[type_]))) == 1


@pytest.mark.parametrize("type_", sorted(RELATIONS))
def test_relation_category_is_mapped_in_the_annotated_direction(profile, source, roles,
                                                                type_):
    role = roles[type_]
    subject_type, object_type = role.allowed[0], role.objects[0]
    result, coverage = run(profile, source, [
        entity(subject_type, "a-subj", SUBJ, "#S"),
        entity(object_type, "a-obj", OBJ, "#O"),
        Annotation("a-rel", Target("b1", *PASSAGE), type_,
                   {"ref": "#S", "corresp": "#a-obj"})])
    assert coverage["a-rel"].status == TRANSFORMED
    obj = resource_of(result, "a-obj")
    predicate = RELATIONS[type_]
    triple = (S, predicate, obj)
    assert triple in result.graph, (type_, subject_type, object_type)
    assert origins(result, triple) == {"a-rel"}
    # nothing inverse, symmetric or inferred
    assert (obj, predicate, S) not in result.graph
    derived = {t for t in result.graph if "a-rel" in origins(result, t)}
    if type_ == "witnesses":  # the flattened role of the initial mapping, written on the event
        assert derived == {triple, (S, crm("P14.1_in_the_role_of"), ex("Witness"))}
    else:
        assert derived == {triple}


def test_kinship_direction_follows_the_annotation(profile, source):
    """Martín --father--> Pero gives no Pero --child--> Martín, and vice versa."""
    for type_, inverse in (("father", "child"), ("mother", "child"), ("child", "father"),
                           ("spouse", "spouse")):
        result, _ = run(profile, source, [
            entity("person", "a-subj", SUBJ, "#S"), entity("person", "a-obj", OBJ, "#O"),
            Annotation("a-rel", Target("b1", *PASSAGE), type_,
                       {"ref": "#S", "corresp": "#a-obj"})])
        graph = result.graph
        assert (S, RELATIONS[type_], ex("O")) in graph
        assert (ex("O"), RELATIONS[inverse], S) not in graph
        assert (ex("O"), RELATIONS[type_], S) not in graph


def test_every_mapping_rule_is_reachable_from_the_profile(profile):
    """No orphan rule: each rule selects an element the profile can generate."""
    mapping = load_mapping(MAPPING)
    fixed = {(rule.element, spec.fixed) for rule in profile.rules
             for spec in rule.attributes if spec.fixed}
    elements = {rule.element for rule in profile.rules}
    for rule in mapping.rules:
        assert rule.element in elements, rule.id
        if rule.match is not None and rule.match.attribute == "type":
            assert (rule.element, rule.match.equals) in fixed, rule.id


@pytest.mark.parametrize("copy", [
    "examples/d77/mapping/mapping.json", "examples/d93/mapping/mapping.json",
    "examples/prosopography/mapping/mapping.json",
    "examples/d77/project/mappings/mapping.json",
    "examples/d93/project/mappings/mapping.json",
    "examples/prosopography/project/mappings/mapping.json"])
def test_bundled_mckg_examples_carry_the_general_mapping(copy):
    general = load_mapping(MAPPING)
    bundled = load_mapping(ROOT / copy)
    assert bundled == general
    assert any(r.id == "relation-child" for r in bundled.rules)
