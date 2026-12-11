"""The repository layout: canonical resources, self-contained examples,
the evaluation index and robust paths."""

import importlib.util
import re
import subprocess
import sys
from pathlib import Path

import pytest
from rdflib import Graph
from rdflib.compare import isomorphic

from semquill.mapping.serialization import load_mapping
from semquill.profiles.package import read_package
from semquill.project import workflow as wf
from semquill.project.persistence import open_project
from semquill.validation.shapes import load_shapes

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "examples"


def _tool(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("tool", ["build_profiles", "build_examples"])
def test_copies_never_diverge_from_their_canonical_sources(tool):
    assert _tool(tool).main(["--check"]) == 0


def test_tools_do_not_depend_on_the_working_directory(tmp_path):
    for tool in ("build_profiles", "build_examples"):
        done = subprocess.run([sys.executable, str(ROOT / "tools" / f"{tool}.py"), "--check"],
                              cwd=tmp_path, capture_output=True, text=True)
        assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.parametrize("case,name,files", [
    ("d93", "D93", ["source/D93.txt", "profile/mckg-profile.zip", "mapping/mapping.json",
                    "shapes/mckg-source.strict.shacl.ttl", "reference/D93.ttl",
                    "project/project.json", "README.md"]),
    ("d77", "D77", ["source/D77.txt", "profile/mckg-profile.zip", "mapping/mapping.json",
                    "shapes/mckg-source.strict.shacl.ttl", "reference/D77.ttl",
                    "project/project.json", "README.md"]),
    ("publications", None, ["source/publications.txt", "profile/publications-profile.zip",
                            "mapping/mapping.json", "shapes/shapes.ttl", "README.md"]),
    ("prosopography", None, ["source/synthetic-charter.txt", "profile/mckg-profile.zip",
                             "mapping/mapping.json", "shapes/mckg-extended.shacl.ttl",
                             "reference/expected.ttl", "project/project.json", "README.md"]),
])
def test_examples_are_self_contained(case, name, files):
    folder = EXAMPLES / case
    for rel in files:
        assert (folder / rel).is_file(), rel
    readme = (folder / "README.md").read_text(encoding="utf-8")
    for rel in files[:-1]:
        if not rel.startswith("project/"):
            assert rel in readme, f"{rel} not explained in {case}/README.md"
    read_package(folder / [f for f in files if f.endswith(".zip")][0])
    load_mapping(folder / "mapping" / "mapping.json")
    load_shapes(folder / [f for f in files if f.startswith("shapes/")][0])


@pytest.mark.parametrize("case,name,triples", [("d93", "D93", 101), ("d77", "D77", 124)])
def test_base_projects_reproduce_the_frozen_evaluation(case, name, triples):
    """The previous ready projects (initial annotations + MCKG v5 + explicit kinship),
    kept as base-project/, still give the RDF of the initial projects."""
    p = open_project(ROOT / "evaluation" / case / "base-project")
    assert p.profile.id == "mckg-categorised" and p.profile.version == "5"
    roles = wf.classify(p.profile)
    assert wf.check_integrity(p.annotations, p.source, roles, p.records) == []
    tei = p.generate_tei()
    assert p.validate_tei().conforms and wf.tei_conservation(p, tei).conserved
    graph = p.generate_rdf().graph
    initial = open_project(ROOT / "evaluation" / case / "initial-project")  # with its own per-charter mapping
    initial.generate_tei()
    frozen = initial.generate_rdf().graph
    assert len(graph) == triples and isomorphic(graph, frozen)
    assert p.validate_shacl().conforms


def test_evaluation_index_points_to_existing_material():
    text = (ROOT / "evaluation" / "README.md").read_text(encoding="utf-8")
    paths = set(re.findall(r"`((?:examples|docs|evaluation|configurations|tests|tools)/[^`*{…]+?)`", text))
    assert len(paths) > 15
    missing = [p for p in sorted(paths) if not (ROOT / p.split(" ")[0]).exists()]
    assert missing == []


def test_examples_index_and_distribution_list_match():
    text = (EXAMPLES / "README.md").read_text(encoding="utf-8")
    for link in re.findall(r"\]\(([^)]+)\)", text):
        assert (EXAMPLES / link).exists(), link
    spec = importlib.util.spec_from_file_location("bw", ROOT / "packaging" / "build_windows.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for example in module.DISTRIBUTED_EXAMPLES:
        assert (EXAMPLES / example / "README.md").is_file(), example
    assert "mckg" not in module.DISTRIBUTED_EXAMPLES  # the MCKG source material is not distributed as an example


@pytest.mark.parametrize("case,name,triples", [("d93", "D93", 108), ("d77", "D77", 133)])
def test_ready_projects_are_the_evaluated_projects(case, name, triples):
    """examples/<case>/project is the evaluated project of the reference-guided
    evaluation, byte for byte, and gives its expected TEI and RDF (examples/<case>/expected)."""
    evaluated = ROOT / "evaluation" / case / "project"
    ready = EXAMPLES / case / "project"
    files = sorted(p.relative_to(evaluated) for p in evaluated.rglob("*") if p.is_file())
    assert files == sorted(p.relative_to(ready) for p in ready.rglob("*") if p.is_file())
    assert all((ready / f).read_bytes() == (evaluated / f).read_bytes() for f in files)
    p = open_project(ready)
    tei = p.generate_tei()
    assert p.validate_tei().conforms and wf.tei_conservation(p, tei).conserved
    assert tei.to_bytes() == (EXAMPLES / case / "expected" / f"{name}.tei.xml").read_bytes()
    graph = p.generate_rdf().graph
    assert len(graph) == triples
    assert isomorphic(graph, Graph().parse(EXAMPLES / case / "expected" / f"{name}.ttl"))
    assert p.validate_shacl().conforms


@pytest.mark.parametrize("case,name", [("publications", "publications"),
                                       ("prosopography", "synthetic-charter")])
def test_synthetic_ready_projects_are_complete(case, name):
    p = open_project(EXAMPLES / case / "project")
    assert wf.check_integrity(p.annotations, p.source, wf.classify(p.profile), p.records) == []
    tei = p.generate_tei()
    assert p.validate_tei().conforms and wf.tei_conservation(p, tei).conserved
    graph = p.generate_rdf().graph
    assert isomorphic(graph, Graph().parse(EXAMPLES / case / "expected" / f"{name}.ttl"))
    assert p.validate_shacl().conforms
