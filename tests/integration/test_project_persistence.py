"""Boundary: Project -> project directory -> Project -> TEI -> Relax NG."""

import hashlib
import json
import shutil
from pathlib import Path

import pytest
from lxml import etree

from semquill.domain.annotation import Target
from semquill.domain.artifacts import Artifact as A
from semquill.domain.artifacts import ArtifactState as S
from semquill.domain.artifacts import StaleArtifactError
from semquill.importers.txt import import_txt
from semquill.profiles.loader import builtin_profile
from semquill.project.persistence import open_project, save_project
from semquill.project.project import Project

LETTER = Path(__file__).parents[1] / "competency" / "data" / "lovelace_letter.txt"


def span(block, text):
    start = block.text.index(text)
    return Target(block.id, start, start + len(text))


@pytest.fixture
def original(tmp_path):
    path = tmp_path / "external" / "letter.txt"
    path.parent.mkdir()
    shutil.copyfile(LETTER, path)
    return path


@pytest.fixture
def project(original):
    source = import_txt(original)
    p = Project(source, builtin_profile())
    title, letter, _ = source.blocks
    p.annotate(span(title, "Ada Lovelace"), "person", {"ref": "https://www.wikidata.org/wiki/Q7259"})
    p.annotate(span(letter, "London on 1843-07-10"), "place")
    p.annotate(span(letter, "1843-07-10"), "date", {"when": "1843-07-10"})  # nested
    return p


def authoritative(p: Project):
    s, prof = p.source, p.profile
    return (
        (s.id, s.checksum, s.media_type, s.importer_id, s.importer_version, s.blocks,
         Path(s.original_file).name),
        p.annotations,
        (prof.id, prof.version, prof.label, prof.rules, prof.schema_path.read_bytes()),
    )


def test_save_reopen_is_lossless(project, tmp_path):
    save_project(project, tmp_path / "proj")
    reopened = open_project(tmp_path / "proj")
    assert authoritative(reopened) == authoritative(project)


def test_annotation_identity_and_targets_survive(project, tmp_path):
    save_project(project, tmp_path / "proj")
    reopened = open_project(tmp_path / "proj")
    for before, after in zip(project.annotations, reopened.annotations, strict=True):
        assert after.id == before.id
        assert after.target == before.target  # block_id, start, end
        assert after.type == before.type
        assert dict(after.properties) == dict(before.properties)
        assert after.profile_rule_id == before.profile_rule_id
        assert after.annotated_text(reopened.source) == before.annotated_text(project.source)


def test_source_bytes_preserved_and_checksummed(project, original, tmp_path):
    raw = original.read_bytes()
    save_project(project, tmp_path / "proj")
    assert (tmp_path / "proj" / "source" / "letter.txt").read_bytes() == raw
    meta = json.loads((tmp_path / "proj" / "project.json").read_text(encoding="utf-8"))
    assert meta["source"]["sha256"] == hashlib.sha256(raw).hexdigest()
    assert meta["project_format_version"] == 1
    assert original.read_bytes() == raw  # external original untouched


def test_project_files_hold_only_authoritative_state(project, tmp_path):
    project.generate_tei()
    project.validate_tei()
    save_project(project, tmp_path / "proj")
    root = tmp_path / "proj"
    files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    assert files == [
        "annotations.json",
        "profile/profile.json",
        "profile/tei_minimal.rng",
        "project.json",
        "source/letter.txt",
    ]
    text = (root / "project.json").read_text(encoding="utf-8")
    assert str(tmp_path) not in text
    assert tmp_path.as_posix() not in text


def test_regenerated_tei_is_equivalent_and_valid(project, tmp_path):
    before = project.generate_tei()
    assert project.validate_tei().conforms
    save_project(project, tmp_path / "proj")
    reopened = open_project(tmp_path / "proj")
    after = reopened.generate_tei()
    assert etree.tostring(after.tree, method="c14n") == etree.tostring(before.tree, method="c14n")
    assert after.annotation_to_xml_id == before.annotation_to_xml_id
    for ann_id, xml_id in after.annotation_to_xml_id.items():
        assert xml_id == ann_id
        assert after.node(xml_id) is not None
    report = reopened.validate_tei()
    assert report.conforms
    assert report.results == ()


def test_derived_artifacts_not_current_after_reopen(project, tmp_path):
    project.generate_tei()
    project.validate_tei()
    save_project(project, tmp_path / "proj")
    reopened = open_project(tmp_path / "proj")
    for inp in (A.SOURCE, A.PROFILE, A.ANNOTATIONS):
        assert reopened.state(inp) is S.CURRENT
    for derived in (A.TEI, A.TEI_VALIDATION, A.RDF, A.PROVENANCE, A.SHACL_VALIDATION):
        assert reopened.state(derived) is S.MISSING
    with pytest.raises(StaleArtifactError):
        reopened.tei
    with pytest.raises(StaleArtifactError):
        reopened.tei_report


def test_project_is_movable_and_independent_of_original(project, original, tmp_path):
    save_project(project, tmp_path / "proj")
    original.unlink()
    moved = Path(shutil.move(tmp_path / "proj", tmp_path / "elsewhere" / "renamed"))
    reopened = open_project(moved)
    assert reopened.annotations == project.annotations
    assert Path(reopened.source.original_file).parent == moved / "source"
    assert reopened.generate_tei().annotation_to_xml_id
    assert reopened.validate_tei().conforms


def test_edit_and_resave_reopened_project(project, tmp_path):
    save_project(project, tmp_path / "proj")
    reopened = open_project(tmp_path / "proj")
    title = reopened.source.blocks[0]
    added = reopened.annotate(span(title, "Charles Babbage"), "person")
    removed = reopened.annotations[0]
    reopened.delete_annotation(removed.id)
    save_project(reopened, tmp_path / "proj")  # in place
    again = open_project(tmp_path / "proj")
    ids = {a.id for a in again.annotations}
    assert added.id in ids
    assert removed.id not in ids
    assert again.annotations == reopened.annotations


def test_resave_uses_project_copy_when_original_changed(project, original, tmp_path):
    save_project(project, tmp_path / "proj")
    original.write_bytes(b"changed externally")
    save_project(project, tmp_path / "proj")  # falls back to the preserved copy
    assert open_project(tmp_path / "proj").source.checksum == project.source.checksum
