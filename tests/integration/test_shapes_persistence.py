"""Boundary: project with shapes -> directory -> reopened project -> SHACL."""

import dataclasses
import json
import shutil
from pathlib import Path

import pytest
from rdflib import BNode
from rdflib.compare import isomorphic

from semquill.domain.annotation import Target
from semquill.domain.artifacts import Artifact as A
from semquill.domain.artifacts import ArtifactState as S
from semquill.domain.artifacts import StaleArtifactError
from semquill.importers.txt import import_txt
from semquill.mapping.serialization import mapping_from_dict
from semquill.profiles.loader import builtin_profile
from semquill.project.persistence import PersistenceError, open_project, save_project
from semquill.project.project import Project
from semquill.validation.shapes import ShapesGraph

# Deliberately unusual formatting/comments: the original bytes must be kept.
SHAPES = """# Persons need a birth date
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix schema: <https://schema.org/> .

<https://example.org/shapes#PersonShape>   a sh:NodeShape ;
    sh:targetClass schema:Person ;
    sh:property [ sh:path schema:birthDate ; sh:minCount 1 ] .
""".encode("utf-8")

MAPPING = mapping_from_dict({
    "id": "m", "version": "1", "base": "https://example.org/id/",
    "namespaces": {"schema": "https://schema.org/"},
    "rules": [{"id": "person", "element": "persName",
               "subject": {"source": "attribute", "attribute": "ref"},
               "types": ["schema:Person"],
               "properties": [{"predicate": "schema:name", "source": "text"}]}],
})


@pytest.fixture
def project(tmp_path):
    src = tmp_path / "lorca.txt"
    src.write_bytes("Federico García Lorca nació en 1898.\n".encode("utf-8"))
    p = Project(import_txt(src), builtin_profile(), mapping=MAPPING,
                shapes=ShapesGraph.from_bytes(SHAPES, "persons.ttl"))
    p.annotate(Target("b1", 0, 21), "person", {"ref": "#lorca"})
    return p


def equivalent(report):
    """Report contents up to blank-node identity (anonymous shapes get fresh ids per parse)."""
    def norm(term):
        return "_:blank" if isinstance(term, BNode) else term
    return report.conforms, [
        dataclasses.replace(r, source_shape=norm(r.source_shape), result_path=norm(r.result_path),
                            value=norm(r.value), focus_node=norm(r.focus_node))
        for r in report.results
    ]


def run(p: Project):
    p.generate_tei()
    p.generate_rdf()
    return p.validate_shacl()


def test_shapes_survive_save_reopen(project, tmp_path):
    save_project(project, tmp_path / "proj")
    stored = tmp_path / "proj" / "shapes" / "shapes.ttl"
    assert stored.read_bytes() == SHAPES
    meta = json.loads((tmp_path / "proj" / "project.json").read_text("utf-8"))
    assert meta["shapes"] == {"path": "shapes/shapes.ttl",
                              "sha256": project.shapes.checksum.removeprefix("sha256:"),
                              "origin": "persons.ttl"}
    reopened = open_project(tmp_path / "proj")
    assert reopened.shapes == project.shapes
    assert reopened.shapes.data == SHAPES
    assert isomorphic(reopened.shapes.graph, project.shapes.graph)


def test_report_not_persisted_and_regenerated_equivalently(project, tmp_path):
    before = run(project)
    assert before.conforms is False
    save_project(project, tmp_path / "proj")
    root = tmp_path / "proj"
    files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    assert files == ["annotations.json", "mappings/mapping.json", "profile/profile.json",
                     "profile/tei_minimal.rng", "project.json", "shapes/shapes.ttl",
                     "source/lorca.txt"]

    reopened = open_project(root)
    assert reopened.state(A.SHAPES) is S.CURRENT
    assert reopened.state(A.SHACL_VALIDATION) is S.MISSING
    with pytest.raises(StaleArtifactError):
        reopened.shacl_report
    after = run(reopened)
    assert equivalent(after) == equivalent(before)  # same conformance, results, traces
    assert after.results[0].trace_target == before.results[0].trace_target


def test_moved_project_still_validates(project, tmp_path):
    before = run(project)
    save_project(project, tmp_path / "proj")
    moved = Path(shutil.move(tmp_path / "proj", tmp_path / "elsewhere" / "p2"))
    assert equivalent(run(open_project(moved))) == equivalent(before)


def test_modified_shapes_detected(project, tmp_path):
    save_project(project, tmp_path / "proj")
    stored = tmp_path / "proj" / "shapes" / "shapes.ttl"
    stored.write_bytes(stored.read_bytes().replace(b"sh:minCount 1", b"sh:minCount 0"))
    with pytest.raises(PersistenceError, match="checksum"):
        open_project(tmp_path / "proj")


def test_missing_shapes_file_fails(project, tmp_path):
    save_project(project, tmp_path / "proj")
    (tmp_path / "proj" / "shapes" / "shapes.ttl").unlink()
    with pytest.raises(PersistenceError):
        open_project(tmp_path / "proj")


def edit_meta(root, change):
    path = root / "project.json"
    data = json.loads(path.read_text("utf-8"))
    change(data)
    path.write_text(json.dumps(data), encoding="utf-8")


@pytest.mark.parametrize("change", [
    lambda d: d["shapes"].pop("sha256"),
    lambda d: d["shapes"].update(path="../shapes.ttl"),
    lambda d: d["shapes"].update(origin=3),
    lambda d: d.update(shapes="shapes/shapes.ttl"),
])
def test_malformed_shapes_reference_fails(project, tmp_path, change):
    save_project(project, tmp_path / "proj")
    edit_meta(tmp_path / "proj", change)
    with pytest.raises(PersistenceError):
        open_project(tmp_path / "proj")


def test_malformed_turtle_with_matching_checksum_fails(project, tmp_path):
    import hashlib

    save_project(project, tmp_path / "proj")
    bad = b"not turtle at all"
    (tmp_path / "proj" / "shapes" / "shapes.ttl").write_bytes(bad)
    edit_meta(tmp_path / "proj", lambda d: d["shapes"].update(sha256=hashlib.sha256(bad).hexdigest()))
    with pytest.raises(PersistenceError, match="invalid shapes"):
        open_project(tmp_path / "proj")


def test_project_without_shapes_has_no_entry(tmp_path):
    src = tmp_path / "a.txt"
    src.write_bytes(b"Text.")
    save_project(Project(import_txt(src), builtin_profile()), tmp_path / "proj")
    meta = json.loads((tmp_path / "proj" / "project.json").read_text("utf-8"))
    assert "shapes" not in meta
    assert open_project(tmp_path / "proj").shapes is None
