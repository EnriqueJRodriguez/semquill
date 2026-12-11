"""Importing a profile kept as plain files: a profile JSON or the Relax NG schema it uses."""

import json
import shutil
from pathlib import Path

import pytest

from semquill.profiles.loader import load_profile
from semquill.profiles.package import PackageError, read_package

ROOT = Path(__file__).parents[2]
PROFILES = [ROOT / "tests" / "fixtures" / "mckg" / "typed-d77" / "profile" / "profile.json",
            ROOT / "tests" / "fixtures" / "mckg" / "linked-d77" / "profile" / "profile.json",
            ROOT / "evaluation" / "d93" / "initial-project" / "profile" / "profile.json"]


@pytest.mark.parametrize("path", PROFILES, ids=lambda p: p.parent.parent.name)
def test_profile_json_and_its_schema_import_as_the_loaded_profile(path):
    expected = load_profile(path)
    schema = path.parent / json.loads(path.read_text(encoding="utf-8"))["schema"]
    for source in (path, schema):
        profile = read_package(source)
        assert (profile.id, profile.version, profile.rules) == \
            (expected.id, expected.version, expected.rules)
        # the bundled byte-identical schema is used, not the file next to the JSON
        assert profile.schema_path != schema.resolve()
        assert profile.schema_path.read_bytes() == schema.read_bytes()


def copy_profile(tmp_path, data=None, schema_bytes=None):
    src = PROFILES[1]
    data = data or json.loads(src.read_text(encoding="utf-8"))
    (tmp_path / "profile.json").write_text(json.dumps(data), encoding="utf-8")
    target = tmp_path / data["schema"] if "/" not in data["schema"] else tmp_path / "x.rng"
    if schema_bytes is None:
        shutil.copy(src.parent / "tei_linked.rng", target)
    else:
        target.write_bytes(schema_bytes)
    return tmp_path / "profile.json"


def test_modified_schema_is_refused(tmp_path):
    path = copy_profile(tmp_path, schema_bytes=b"<grammar/>")
    with pytest.raises(PackageError, match="not a supported schema"):
        read_package(path)
    with pytest.raises(PackageError, match="not a supported schema"):
        read_package(tmp_path / "tei_linked.rng")


def test_schema_outside_the_directory_is_refused(tmp_path):
    data = json.loads(PROFILES[1].read_text(encoding="utf-8"))
    data["schema"] = "../tei_linked.rng"
    with pytest.raises(PackageError, match="same directory"):
        read_package(copy_profile(tmp_path, data))


def test_missing_schema_is_reported(tmp_path):
    path = copy_profile(tmp_path)
    (tmp_path / "tei_linked.rng").unlink()
    with pytest.raises(PackageError, match="cannot be read"):
        read_package(path)


def test_schema_without_a_unique_profile_is_refused(tmp_path):
    copy_profile(tmp_path)
    shutil.copy(tmp_path / "profile.json", tmp_path / "other.json")
    with pytest.raises(PackageError, match="schema alone is not a profile"):
        read_package(tmp_path / "tei_linked.rng")
    lonely = tmp_path / "lonely"
    lonely.mkdir()
    shutil.copy(tmp_path / "tei_linked.rng", lonely)
    with pytest.raises(PackageError, match="found: none"):
        read_package(lonely / "tei_linked.rng")


def test_unknown_keys_are_refused_as_in_packages(tmp_path):
    data = json.loads(PROFILES[1].read_text(encoding="utf-8"))
    data["extra"] = 1
    with pytest.raises(PackageError, match="profile.json: unsupported key"):
        read_package(copy_profile(tmp_path, data))


