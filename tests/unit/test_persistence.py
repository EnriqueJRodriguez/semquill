"""Persistence failure modes: every corrupt or malformed project fails explicitly."""

import json
from pathlib import Path

import pytest

from semquill.domain.annotation import Target
from semquill.importers.txt import import_txt
from semquill.profiles.loader import builtin_profile
from semquill.project.persistence import (
    PersistenceError,
    SourceIntegrityError,
    UnsupportedFormatVersionError,
    open_project,
    save_project,
)
from semquill.project.project import Project


@pytest.fixture
def saved(tmp_path):
    src = tmp_path / "doc.txt"
    src.write_bytes(b"Ada Lovelace met Babbage.\n\nLondon, 1843.\n")
    project = Project(import_txt(src), builtin_profile())
    project.annotate(Target("b1", 0, 12), "person", {"ref": "https://x.org/ada"})
    project.annotate(Target("b2", 8, 12), "date", {"when": "1843"})
    return save_project(project, tmp_path / "proj")


def edit_json(path: Path, change):
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data), encoding="utf-8")


def edit_first_annotation(saved, change):
    edit_json(saved / "annotations.json", lambda d: change(d["annotations"][0]))


def test_round_trip_baseline(saved):
    assert len(open_project(saved).annotations) == 2


def test_corrupted_source_fails(saved):
    stored = saved / "source" / "doc.txt"
    stored.write_bytes(stored.read_bytes().replace(b"Ada", b"Eve"))
    with pytest.raises(SourceIntegrityError):
        open_project(saved)


@pytest.mark.parametrize("version", [0, 4, 99, "1", 1.0, True, None])  # current format: 3
def test_unsupported_or_invalid_format_version(saved, version):
    edit_json(saved / "project.json", lambda d: d.update(project_format_version=version))
    with pytest.raises(PersistenceError):
        open_project(saved)


def test_future_version_is_specific_error(saved):
    edit_json(saved / "project.json", lambda d: d.update(project_format_version=4))
    with pytest.raises(UnsupportedFormatVersionError):
        open_project(saved)


def test_missing_version_fails(saved):
    edit_json(saved / "project.json", lambda d: d.pop("project_format_version"))
    with pytest.raises(PersistenceError):
        open_project(saved)


@pytest.mark.parametrize("content", ["{not json", "[]", '"x"', ""])
def test_malformed_project_json(saved, content):
    (saved / "project.json").write_text(content, encoding="utf-8")
    with pytest.raises(PersistenceError):
        open_project(saved)


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d.pop("source"),
        lambda d: d["source"].pop("sha256"),
        lambda d: d.update(source=[]),
        lambda d: d["source"].update(path="/etc/passwd"),
        lambda d: d["source"].update(path="C:/Windows/win.ini"),
        lambda d: d["source"].update(path="../doc.txt"),
        lambda d: d["source"].update(importer_id="docx"),
        lambda d: d["source"].update(importer_version="0"),
        lambda d: d["source"].update(media_type="text/html"),
        lambda d: d.pop("profile"),
        lambda d: d.pop("annotations"),
    ],
)
def test_malformed_project_metadata(saved, change):
    edit_json(saved / "project.json", change)
    with pytest.raises(PersistenceError):
        open_project(saved)


@pytest.mark.parametrize(
    "rel",
    [
        "project.json",
        "annotations.json",
        "source/doc.txt",
        "profile/profile.json",
        "profile/tei_minimal.rng",
    ],
)
def test_missing_required_file(saved, rel):
    (saved / rel).unlink()
    with pytest.raises(PersistenceError):
        open_project(saved)


def test_missing_directory(tmp_path):
    with pytest.raises(PersistenceError):
        open_project(tmp_path / "nope")


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d["profile"].update(id="other"),
        lambda d: d["profile"].update(version="2"),
        lambda d: d["profile"].update(path="profile/missing.json"),
        lambda d: d["profile"].update(schema_sha256="0" * 64),
    ],
)
def test_invalid_profile_reference(saved, change):
    edit_json(saved / "project.json", change)
    with pytest.raises(PersistenceError):
        open_project(saved)


def test_invalid_profile_content(saved):
    (saved / "profile" / "profile.json").write_text('{"id": "x"}', encoding="utf-8")
    with pytest.raises(PersistenceError):
        open_project(saved)


@pytest.mark.parametrize(
    "change",
    [
        lambda a: a["target"].update(block_id="b99"),  # nonexistent block
        lambda a: a["target"].update(end=999),  # offsets out of range
        lambda a: a["target"].update(start=5, end=5),  # empty span
        lambda a: a["target"].update(start="0"),  # wrong type
        lambda a: a["target"].update(start=True),
        lambda a: a.update(text="Somebody"),  # text no longer matches offsets
        lambda a: a.update(type="ghost"),  # type not in profile
        lambda a: a.update(profile_rule_id="date"),  # rule incompatible with type
        lambda a: a.update(properties={"bogus": "1"}),  # property not allowed by profile
        lambda a: a.update(properties={"ref": 3}),
        lambda a: a.update(id="not an ncname"),
        lambda a: a.pop("profile_rule_id"),
        lambda a: a.update(extra="unknown key"),
    ],
)
def test_invalid_annotation_data(saved, change):
    edit_first_annotation(saved, change)
    with pytest.raises(PersistenceError):
        open_project(saved)


def test_duplicate_annotation_ids(saved):
    edit_json(saved / "annotations.json", lambda d: d["annotations"].append(d["annotations"][0]))
    with pytest.raises(PersistenceError):
        open_project(saved)


@pytest.mark.parametrize(
    "content", ["{bad", "[]", '{"annotations": {}}', '{"annotations": [1]}']
)
def test_malformed_annotations_file(saved, content):
    (saved / "annotations.json").write_text(content, encoding="utf-8")
    with pytest.raises(PersistenceError):
        open_project(saved)


def test_null_rule_id_is_rederived(saved):
    edit_first_annotation(saved, lambda a: a.update(profile_rule_id=None))
    assert open_project(saved).annotations[0].profile_rule_id == "person"


def test_refuses_to_overwrite_foreign_directory(saved, tmp_path):
    project = open_project(saved)
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    (foreign / "notes.txt").write_text("keep me", encoding="utf-8")
    with pytest.raises(PersistenceError):
        save_project(project, foreign)
    assert (foreign / "notes.txt").read_text(encoding="utf-8") == "keep me"
    assert not (foreign / "project.json").exists()


def test_refuses_to_overwrite_project_of_other_source(saved, tmp_path):
    other_src = tmp_path / "other.txt"
    other_src.write_bytes(b"Different text.")
    other = Project(import_txt(other_src), builtin_profile())
    with pytest.raises(PersistenceError):
        save_project(other, saved)


def test_save_fails_when_no_matching_source_copy(tmp_path):
    src = tmp_path / "doc.txt"
    src.write_bytes(b"Original.")
    project = Project(import_txt(src), builtin_profile())
    src.write_bytes(b"Tampered.")
    with pytest.raises(SourceIntegrityError):
        save_project(project, tmp_path / "proj")
    assert not (tmp_path / "proj").exists()
