"""Provenance-based diagnosis and repair on the two historical charters (D77, D93).

Two controlled errors are introduced in a copy of each evaluated project:

* annotation error: the mandatory relation from the sale (D77) or the compensation
  (D93) to the party who transfers the title loses its link to that person; strict SHACL
  reports the missing relation, the result is traced to the relation annotation and its
  passage, the diagnosis names the empty link as the field to repair, and restoring the
  link makes the graph conform again;
* mapping error: the predicate of the corresponding mapping rule is replaced by a wrong
  one; SHACL reports the missing relation, the unexpected triple is traced to the rule
  and annotation that produced it, and restoring the rule makes the graph conform again.
"""

from dataclasses import replace
from pathlib import Path

import pytest
from rdflib import URIRef

from semquill.project.persistence import open_project

ROOT = Path(__file__).resolve().parents[2]
PROJECTS = ROOT / "evaluation"
WRONG = "crm:P22_transferred_title_to"

CASES = [  # case, relation annotation type, SHACL property shape, mapping rule
    ("d77", "seller", "Purchase-P18", "relation-seller"),
    ("d93", "transferor", "Acquisition-P18", "relation-transferor"),
]


def run(project):
    project.generate_tei()
    project.generate_rdf()
    return project.validate_shacl()


def hits(report, shape):
    return [r for r in report.results if str(r.source_shape).endswith("/" + shape)]


@pytest.mark.parametrize("case,kind,shape,rule_id", CASES)
def test_missing_relation_is_traced_to_its_annotation_and_repaired(case, kind, shape, rule_id):
    project = open_project(PROJECTS / case / "project")
    assert run(project).conforms
    relation = next(a for a in project.annotations if a.type == kind)
    properties = dict(relation.properties)
    project.modify_annotation(relation.id, properties={"ref": properties["ref"]})

    report = run(project)
    (result,) = hits(report, shape)
    assert any(t.kind == "annotation" and t.id == relation.id for t in result.trace_targets)
    origins = [project.origin(t) for t in result.trace_targets]
    assert any(o.annotation_id == relation.id
               and o.passage == relation.annotated_text(project.source) for o in origins)
    guidance = project.diagnose(result).repair
    assert guidance.establishes_cause
    assert (guidance.unique.annotation_id, guidance.unique.attribute,
            guidance.unique.mapping_rule_id) == (relation.id, "corresp", rule_id)

    project.modify_annotation(relation.id, properties=properties)
    assert run(project).conforms


@pytest.mark.parametrize("case,kind,shape,rule_id", CASES)
def test_wrong_predicate_is_traced_to_its_rule_and_repaired(case, kind, shape, rule_id):
    project = open_project(PROJECTS / case / "project")
    correct = project.mapping
    rule = correct.rule(rule_id)
    wrong_rule = replace(rule, properties=(replace(rule.properties[0], predicate=WRONG),
                                           *rule.properties[1:]))
    project.set_mapping(correct.with_rule(wrong_rule))

    report = run(project)
    assert hits(report, shape)
    wrong = URIRef(correct.resolve_iri(WRONG))
    # The wrong predicate is a legitimate one for other relations (the buyers): the
    # unexpected triples are those whose provenance records name the altered rule.
    wrong_triples = [t for t in project.rdf if t[1] == wrong and any(
        r.mapping_rule_id == rule_id for r in project.provenance.for_triple(t))]
    assert wrong_triples
    relation = next(a for a in project.annotations if a.type == kind)
    records = [r for t in wrong_triples for r in project.provenance.for_triple(t)
               if r.mapping_rule_id == rule_id]
    assert {r.annotation_id for r in records} == {relation.id}

    project.set_mapping(correct)
    assert run(project).conforms
    assert not any(t in project.rdf for t in wrong_triples)
