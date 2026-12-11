"""Reference-guided evaluation of D77 and D93 (evaluation/)."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / "evaluation"
TOOL = HERE / "tools" / "coverage.py"
_spec = importlib.util.spec_from_file_location("documentary_coverage", TOOL)
tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tool)

CASES = (("d77", "D77"), ("d93", "D93"))


def results(case):
    return json.loads((HERE / case / "results.json").read_text(encoding="utf-8"))


def test_outputs_are_reproduced_byte_for_byte():
    run = subprocess.run([sys.executable, str(TOOL), "--check"], cwd=ROOT,
                         capture_output=True, text=True, encoding="utf-8")
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.parametrize("case,name", CASES)
def test_every_reference_triple_belongs_to_exactly_one_unit(case, name):
    from rdflib import Graph
    inventory = json.loads((HERE / case / "inventory.json").read_text(encoding="utf-8"))
    reference = Graph().parse(ROOT / "evaluation" / "reference-materials" / f"{name}.ttl")
    assert tool.check_partition(inventory, reference) == []
    categories = {c for u in inventory["units"] for _, c in u["reference"]}
    assert categories <= {"explicit", "normalisation", "auxiliary", "external", "editorial",
                          "identification", "uncertain"}


@pytest.mark.parametrize("case", ("d77", "d93"))
def test_every_target_unit_is_represented_and_nothing_is_unexpected(case):
    r = results(case)
    for unit in r["units"]:
        assert unit["status"] == "represented" and "limitation" not in unit, unit
    assert r["coverage"]["not_represented"] == 0
    assert r["coverage"]["triples_outside_expected"] == []


@pytest.mark.parametrize("case,represented,target,in_scope",
                         (("d77", 114, 114, 130), ("d93", 91, 91, 123)))
def test_coverage_figures(case, represented, target, in_scope):
    """The target is what the reference graph states and the text supports: the in-scope
    units with a reference triple (researcher decision, 2026-12-08)."""
    c = results(case)["coverage"]
    assert (c["represented"], c["target"], c["in_scope"]) == (represented, target, in_scope)
    assert c["annotated"] == c["tei"] == c["rdf"] == represented
    inventory = json.loads((HERE / case / "inventory.json").read_text(encoding="utf-8"))
    assert target == sum(1 for u in inventory["units"] if u["scope"] == "in" and u["reference"])


def test_every_reference_triple_of_the_target_is_generated():
    # D77.ttl typed the price crm:E97_MonetaryAmount (an erratum) until the researcher
    # corrected it to crm:E97_Monetary_Amount, the class the mapping states (2026-12-10)
    for case, total in (("d77", 126), ("d93", 103)):
        c = results(case)["coverage"]
        assert c["reference_triples_missing"] == []
        assert c["reference_triples_generated"] == total
    for case, n in (("d77", 7), ("d93", 5)):  # only the written forms go beyond the reference
        beyond = results(case)["coverage"]["beyond_reference"]
        assert beyond["units"] == beyond["represented"] == len(beyond["triples"]) == n
        assert all("crm:P1_is_identified_by" in t for t in beyond["triples"])


@pytest.mark.parametrize("case", ("d77", "d93"))
def test_evaluated_project_keeps_the_canonical_configuration_and_the_ready_graph(case):
    r = results(case)
    config = r["project"]["configuration"]
    assert config["profile_is_canonical"] and config["mapping_is_canonical"]
    assert not r["project"]["integrity_issues"]
    # every statement of the ready project is kept
    assert r["project"]["base_triples_not_generated"] == []
    assert r["project"]["base_graph_contained"]
    assert r["tei"]["relax_ng_and_pointers_conform"] and r["tei"]["conserved"]
    assert r["rdf"]["triples_with_derivation"] == r["rdf"]["triples"]
    assert r["rdf"]["base_project_triples"] == {"d77": 124, "d93": 101}[case]


def test_both_graphs_conform_to_the_shapes():
    for case in ("d77", "d93"):
        shacl = results(case)["shacl"]
        assert shacl["project_shapes"] == {"conforms": True, "results": []}
        assert shacl["strict_source_shapes"] == {"conforms": True, "results": []}


def test_the_d77_reference_states_the_corrected_class():
    """The class IRI of the D77 price was corrected by the MCKG researcher
    (crm:E97_MonetaryAmount, which is not a CIDOC CRM IRI, to crm:E97_Monetary_Amount)."""
    from rdflib import Graph, URIRef
    from rdflib.namespace import RDF
    crm = "http://www.cidoc-crm.org/cidoc-crm/"
    payment = URIRef("http://example.org/D77payment")
    current = Graph().parse(ROOT / "evaluation" / "reference-materials" / "D77.ttl")
    assert set(current.objects(payment, RDF.type)) == {URIRef(crm + "E97_Monetary_Amount")}
    assert len(current) == 133


@pytest.mark.parametrize("case,name", CASES)
def test_evaluated_projects_open_and_regenerate_the_same_rdf(case, name):
    from rdflib import Graph
    from rdflib.compare import isomorphic

    from semquill.project.persistence import open_project
    project = open_project(HERE / case / "project")
    assert json.loads((HERE / case / "project" / "project.json").read_text(
        encoding="utf-8"))["project_format_version"] == 3  # regularised forms
    assert sum(a.regularised is not None for a in project.annotations) == {"d77": 7, "d93": 6}[case]
    added = {a.id for a in project.annotations} - {
        a.id for a in open_project(HERE / case / "base-project").annotations}
    assert added == {"d77": {"ann-d77-x04", "ann-d77-x06"},  # number 43, notary
                     "d93": {"ann-d93-x15", "ann-d93-x17"}}[case]  # family name Díaz, notary
    project.generate_tei()
    graph = project.generate_rdf().graph
    assert isomorphic(graph, Graph().parse(HERE / case / "generated" / f"{name}.ttl"))


def test_regularised_forms_and_numbers_are_traced_to_their_passages():
    units = {u["id"]: u for case in ("d77", "d93") for u in results(case)["units"]}
    for unit in ("D77-021", "D77-097", "D77-141", "D93-012", "D93-078", "D93-133"):
        assert units[unit]["status"] == "represented", units[unit]
    assert all(results(case)["coverage"]["not_represented"] == 0 for case in ("d77", "d93"))


def test_the_reference_correction_is_recorded_not_hidden():
    """D93.ttl was corrected by the MCKG researcher (given name Teresa -> Taresa). The unit
    that came only from the error is withdrawn with its reason, not deleted."""
    from rdflib import Graph, Literal, URIRef
    inventory = json.loads((HERE / "d93" / "inventory.json").read_text(encoding="utf-8"))
    unit = next(u for u in inventory["units"] if u["id"] == "D93-013")
    assert unit["scope"] == "withdrawn" and "corrected" in unit["reason"]
    name = URIRef("http://example.org/givenName")
    person = URIRef("http://example.org/D93P142")
    assert set(Graph().parse(ROOT / "evaluation" / "reference-materials" / "D93.ttl").objects(person, name)) == {
        Literal("Taresa")}
