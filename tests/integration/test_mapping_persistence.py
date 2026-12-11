"""Boundary: project with mapping -> directory -> reopened project -> RDF."""

import json

import pytest
from rdflib.compare import isomorphic

from semquill.domain.annotation import Target
from semquill.domain.artifacts import Artifact as A
from semquill.domain.artifacts import ArtifactState as S
from semquill.domain.artifacts import StaleArtifactError
from semquill.importers.txt import import_txt
from semquill.mapping.serialization import mapping_from_dict, mapping_to_dict
from semquill.profiles.loader import builtin_profile
from semquill.project.persistence import PersistenceError, open_project, save_project
from semquill.project.project import Project

MAPPING = {
    "id": "letters-schema",
    "version": "3",
    "base": "https://example.org/id/",
    "namespaces": {"schema": "https://schema.org/", "crm": "http://www.cidoc-crm.org/cidoc-crm/"},
    "rules": [
        {"id": "person", "element": "persName",
         "subject": {"source": "attribute", "attribute": "ref"},
         "types": ["schema:Person"],
         "properties": [{"predicate": "schema:name", "source": "text"}]},
        {"id": "place", "element": "placeName", "subject": {"source": "xml_id"},
         "types": ["crm:E53_Place"], "properties": []},
    ],
}


@pytest.fixture
def project(tmp_path):
    src = tmp_path / "letter.txt"
    src.write_bytes("Federico García Lorca wrote from Granada.\n".encode("utf-8"))
    p = Project(import_txt(src), builtin_profile(), mapping=mapping_from_dict(MAPPING))
    p.annotate(Target("b1", 0, 21), "person", {"ref": "#lorca"})
    p.annotate(Target("b1", 33, 40), "place")
    return p


def test_mapping_survives_save_reopen(project, tmp_path):
    save_project(project, tmp_path / "proj")
    assert json.loads((tmp_path / "proj" / "mappings" / "mapping.json").read_text("utf-8")) == MAPPING
    meta = json.loads((tmp_path / "proj" / "project.json").read_text("utf-8"))
    assert meta["mapping"] == {"path": "mappings/mapping.json", "id": "letters-schema", "version": "3"}
    reopened = open_project(tmp_path / "proj")
    assert reopened.mapping == project.mapping
    assert [r.id for r in reopened.mapping.rules] == ["person", "place"]
    assert dict(reopened.mapping.namespaces) == MAPPING["namespaces"]
    assert mapping_to_dict(reopened.mapping) == MAPPING


def test_reopened_project_regenerates_equivalent_rdf(project, tmp_path):
    project.generate_tei()
    before = project.generate_rdf()
    save_project(project, tmp_path / "proj")
    reopened = open_project(tmp_path / "proj")

    assert reopened.state(A.MAPPING) is S.CURRENT
    for derived in (A.TEI, A.RDF, A.PROVENANCE):
        assert reopened.state(derived) is S.MISSING
    with pytest.raises(StaleArtifactError):
        reopened.rdf
    with pytest.raises(StaleArtifactError):
        reopened.provenance

    reopened.generate_tei()
    after = reopened.generate_rdf()
    assert isomorphic(before.graph, after.graph)
    assert set(after.provenance.resource_records()) == set(before.provenance.resource_records())
    assert set(after.provenance.triple_records()) == set(before.provenance.triple_records())


def test_no_rdf_or_provenance_files_written(project, tmp_path):
    project.generate_tei()
    project.generate_rdf()
    save_project(project, tmp_path / "proj")
    root = tmp_path / "proj"
    files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    assert files == [
        "annotations.json",
        "mappings/mapping.json",
        "profile/profile.json",
        "profile/tei_minimal.rng",
        "project.json",
        "source/letter.txt",
    ]


def test_edited_mapping_is_saved(project, tmp_path):
    save_project(project, tmp_path / "proj")
    reopened = open_project(tmp_path / "proj")
    reopened.set_mapping(reopened.mapping.without_rule("place"))
    save_project(reopened, tmp_path / "proj")
    assert [r.id for r in open_project(tmp_path / "proj").mapping.rules] == ["person"]


def test_project_without_mapping_has_no_mapping_entry(tmp_path):
    src = tmp_path / "a.txt"
    src.write_bytes(b"Text.")
    save_project(Project(import_txt(src), builtin_profile()), tmp_path / "proj")
    meta = json.loads((tmp_path / "proj" / "project.json").read_text("utf-8"))
    assert "mapping" not in meta
    assert open_project(tmp_path / "proj").mapping is None


def edit_json(path, change):
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data), encoding="utf-8")


@pytest.mark.parametrize(
    "target, change",
    [
        ("project.json", lambda d: d["mapping"].update(id="other")),
        ("project.json", lambda d: d["mapping"].update(version="4")),
        ("project.json", lambda d: d["mapping"].update(path="../mapping.json")),
        ("project.json", lambda d: d["mapping"].pop("path")),
        ("project.json", lambda d: d.update(mapping="mappings/mapping.json")),
        ("mappings/mapping.json", lambda d: d["rules"][0]["types"].append("foaf:Person")),
        ("mappings/mapping.json", lambda d: d["rules"].append(d["rules"][0])),
        ("mappings/mapping.json", lambda d: d.pop("namespaces")),
    ],
)
def test_invalid_mapping_fails_on_reopen(project, tmp_path, target, change):
    save_project(project, tmp_path / "proj")
    edit_json(tmp_path / "proj" / target, change)
    with pytest.raises(PersistenceError):
        open_project(tmp_path / "proj")


def test_missing_mapping_file_fails(project, tmp_path):
    save_project(project, tmp_path / "proj")
    (tmp_path / "proj" / "mappings" / "mapping.json").unlink()
    with pytest.raises(PersistenceError):
        open_project(tmp_path / "proj")
