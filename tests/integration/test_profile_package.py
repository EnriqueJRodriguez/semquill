"""Profile packages (export/import) and switching the profile of a project."""

import json
import zipfile
from dataclasses import replace

import pytest

from semquill.domain.artifacts import Artifact as A
from semquill.domain.artifacts import ArtifactState as S
from semquill.domain.annotation import Target
from semquill.domain.profile import AttributeSpec, ProfileError, ProfileRule
from semquill.importers.txt import import_txt
from semquill.profiles.capabilities import MINIMAL_CATALOGUE, duplicate_profile
from semquill.profiles.loader import builtin_profile
from semquill.profiles.package import (
    PackageError,
    collision,
    export_package,
    read_package,
)
from semquill.project.persistence import open_project, save_project
from semquill.project.project import Project


def correspondence():
    rules = (
        ProfileRule("correspondent", "correspondent", "persName", "Correspondent",
                    (AttributeSpec("ref", label="Entity reference"),),
                    description="Name of a person appearing in the letter"),
        ProfileRule("location", "location", "placeName", "Location", (AttributeSpec("ref"),),
                    description="Place mentioned in the letter"),
        ProfileRule("letter-date", "letter-date", "date", "Letter date",
                    (AttributeSpec("when", required=True),),
                    description="Date expression in the letter"),
    )
    return replace(duplicate_profile(builtin_profile(), "historical-correspondence",
                                     "Historical correspondence",
                                     "Inline annotation profile for people, places and dates "
                                     "in historical letters"), rules=rules)


def write_zip(path, entries):
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return path


@pytest.fixture
def package(tmp_path):
    return export_package(correspondence(), tmp_path / "profile.zip")


def entries(package):
    with zipfile.ZipFile(package) as zf:
        return {n: zf.read(n) for n in zf.namelist()}


def test_round_trip_preserves_everything(package):
    imported = read_package(package)
    original = correspondence()
    assert (imported.id, imported.version, imported.label, imported.description) == (
        original.id, original.version, original.label, original.description)
    assert imported.rules == original.rules
    assert imported.schema_path == MINIMAL_CATALOGUE.schema_path
    files = entries(package)
    assert sorted(files) == ["README.md", "profile.json", "schema.rng"]
    assert files["schema.rng"] == MINIMAL_CATALOGUE.schema_path.read_bytes()
    data = json.loads(files["profile.json"])
    assert data["schema"] == "schema.rng"
    assert all(r["construction"] == "inline-span" for r in data["rules"])
    readme = files["README.md"].decode()
    assert "Historical correspondence" in readme and "| Correspondent | `persName`" in readme


def test_export_is_deterministic(package, tmp_path):
    again = export_package(correspondence(), tmp_path / "again.zip")
    assert again.read_bytes() == package.read_bytes()


def test_export_refuses_profiles_outside_the_contract(tmp_path):
    bad = replace(correspondence(), rules=(ProfileRule("v", "v", "app", "Variant"),))
    with pytest.raises(PackageError, match="cannot be exported"):
        export_package(bad, tmp_path / "bad.zip")
    assert not (tmp_path / "bad.zip").exists()


def modified(package, tmp_path, change=None, drop=(), add=None):
    files = entries(package)
    data = json.loads(files["profile.json"])
    if change:
        change(data)
    files["profile.json"] = json.dumps(data).encode()
    for name in drop:
        files.pop(name)
    files.update(add or {})
    return write_zip(tmp_path / "modified.zip", files)


@pytest.mark.parametrize("kwargs, message", [
    ({"drop": ["schema.rng"]}, "missing required file(s): schema.rng"),
    ({"drop": ["profile.json"]}, "missing required file(s): profile.json"),
    ({"add": {"profile.json": b"{not json"}}, "not valid JSON"),
    ({"add": {"extra.py": b"print()"}}, "unexpected file in package: 'extra.py'"),
    ({"add": {"../profile.json": b"{}"}}, "unsafe or nested path"),
    ({"add": {"sub/schema.rng": b""}}, "unsafe or nested path"),
    ({"add": {"/etc/passwd": b""}}, "unsafe or nested path"),
    ({"add": {"schema.rng": b"<grammar/>"}}, "not a supported schema"),
    ({"change": lambda d: d.update(schema="https://example.org/tei_all.rng")},
     "external schemas are not resolved"),
    ({"change": lambda d: d.update(odd="tei.odd")}, "unsupported key(s) ['odd']"),
    ({"change": lambda d: d["rules"][0].update(construction="apparatus", element="app")},
     "construction 'apparatus' is not supported (critical apparatus"),
    ({"change": lambda d: d["rules"][0].update(construction="xyz")},
     "construction 'xyz' is not supported"),
    ({"change": lambda d: d["rules"][0].update(element="app")}, "<app> is not supported"),
    ({"change": lambda d: d["rules"][1]["attributes"].update(when={"required": False})},
     "@when is not allowed on <placeName>"),
])
def test_invalid_packages_are_rejected(package, tmp_path, kwargs, message):
    bad = modified(package, tmp_path, **kwargs)
    with pytest.raises(PackageError) as exc:
        read_package(bad)
    assert message in str(exc.value)


def test_not_a_zip(tmp_path):
    (tmp_path / "x.zip").write_text("hello")
    with pytest.raises(PackageError, match="not a readable profile package"):
        read_package(tmp_path / "x.zip")


def test_identifier_collisions():
    active, incoming = builtin_profile(), correspondence()
    builtin_ids = {active.id}
    assert collision(active, incoming, builtin_ids) is None
    assert "belongs to a built-in profile" in collision(
        incoming, replace(incoming, id=active.id), builtin_ids)
    changed = replace(incoming, label="Other")
    assert "already active" in collision(incoming, changed, builtin_ids)
    assert collision(incoming, replace(changed, version="2"), builtin_ids) is None
    assert collision(incoming, incoming, builtin_ids) is None  # same profile again


# --- switching the profile of a project ------------------------------------------------
@pytest.fixture
def project(tmp_path):
    (tmp_path / "letter.txt").write_text("Antonio Ruiz desde Toledo.", encoding="utf-8")
    return Project(import_txt(tmp_path / "letter.txt"), correspondence())


def test_compatible_profile_change_keeps_annotations_and_stales_tei(project):
    a = project.annotate(Target("b1", 0, 12), "correspondent", {"ref": "#ruiz"})
    project.generate_tei()
    relabelled = replace(project.profile, rules=tuple(
        replace(r, label="Person mentioned") if r.id == "correspondent" else r
        for r in project.profile.rules))
    project.set_profile(relabelled)
    assert project.profile is relabelled and project.annotations == (a,)
    assert project.state(A.TEI) is S.STALE


@pytest.mark.parametrize("change, message", [
    (lambda rules: tuple(r for r in rules if r.id != "correspondent"),
     "annotation type 'correspondent' is not in the new profile"),
    (lambda rules: tuple(replace(r, element="orgName") if r.id == "correspondent" else r
                         for r in rules), "would change from <persName> to <orgName>"),
    (lambda rules: tuple(replace(r, attributes=()) if r.id == "correspondent" else r
                         for r in rules), "property 'ref' not allowed"),
])
def test_profile_changes_that_reinterpret_annotations_are_refused(project, change, message):
    a = project.annotate(Target("b1", 0, 12), "correspondent", {"ref": "#ruiz"})
    project.generate_tei()
    before = (project.profile, project.annotations, project.states.as_dict())
    with pytest.raises(ProfileError) as exc:
        project.set_profile(replace(project.profile, rules=change(project.profile.rules)))
    assert message in str(exc.value) and "“Antonio Ruiz”" in str(exc.value)
    assert (project.profile, project.annotations, project.states.as_dict()) == before
    assert project.annotations == (a,)


def test_custom_profile_survives_save_and_reopen(project, tmp_path):
    project.annotate(Target("b1", 0, 12), "correspondent", {"ref": "#ruiz"})
    save_project(project, tmp_path / "p")
    reopened = open_project(tmp_path / "p")
    assert reopened.profile.rules == project.profile.rules
    assert (reopened.profile.id, reopened.profile.description) == (
        "historical-correspondence", project.profile.description)
    from semquill.profiles.capabilities import check_profile
    assert check_profile(reopened.profile) == []  # stored schema copy is recognised
    reopened.generate_tei()
    assert reopened.validate_tei().conforms


# --- typed references (Phase B1) ---------------------------------------------------------
def typed_profile():
    from semquill.profiles.capabilities import TYPED_CATALOGUE

    rules = tuple(ProfileRule(rid, rid, "rs", label, (AttributeSpec("type", fixed=value),
                                                      AttributeSpec("ref")))
                  for rid, label, value in (("person-mention", "Person mention", "person"),
                                            ("place-mention", "Place mention", "place")))
    return replace(builtin_profile(), id="typed-references", label="Typed references",
                   schema_path=TYPED_CATALOGUE.schema_path, rules=rules)


def test_typed_package_round_trip_preserves_fixed_values(tmp_path):
    from semquill.profiles.capabilities import TYPED_CATALOGUE

    package = export_package(typed_profile(), tmp_path / "typed.zip")
    imported = read_package(package)
    assert imported.rules == typed_profile().rules
    assert imported.schema_path == TYPED_CATALOGUE.schema_path
    data = json.loads(entries(package)["profile.json"])
    assert data["rules"][0]["attributes"]["type"]["fixed"] == "person"
    assert entries(package)["schema.rng"] == TYPED_CATALOGUE.schema_path.read_bytes()


def test_phase_a_package_still_imports():
    from pathlib import Path

    old = Path(__file__).parents[2] / "tests" / "fixtures" / "legacy-correspondence-profile" / \
        "historical-correspondence.zip"
    assert read_package(old).schema_path == MINIMAL_CATALOGUE.schema_path


@pytest.mark.parametrize("change, message", [
    (lambda d: d["rules"][0]["attributes"]["type"].update(fixed="dos palabras"),
     "is not a valid @type"),
    (lambda d: d["rules"][0]["attributes"]["type"].update(required=True),
     "cannot also be required"),
    (lambda d: d["rules"][0]["attributes"]["ref"].update(fixed="#x"),
     "@ref cannot have a fixed value"),
    (lambda d: d["rules"][1].update(id="person-mention", annotation_type="person-mention"),
     "duplicate rule"),
])
def test_invalid_typed_packages_are_rejected(tmp_path, change, message):
    package = export_package(typed_profile(), tmp_path / "typed.zip")
    bad = modified(package, tmp_path, change=change)
    with pytest.raises(PackageError) as exc:
        read_package(bad)
    assert message in str(exc.value)


def test_fixed_value_of_a_used_type_cannot_change(tmp_path):
    (tmp_path / "l.txt").write_text("Clara", encoding="utf-8")
    p = Project(import_txt(tmp_path / "l.txt"), typed_profile())
    p.annotate(Target("b1", 0, 5), "person-mention", {"ref": "#clara"})
    changed = replace(p.profile, rules=tuple(
        replace(r, attributes=(AttributeSpec("type", fixed="persona"), AttributeSpec("ref")))
        if r.id == "person-mention" else r for r in p.profile.rules))
    with pytest.raises(ProfileError, match="would change its fixed TEI attributes"):
        p.set_profile(changed)
    assert p.profile == typed_profile()


def test_typed_profile_survives_save_and_reopen(tmp_path):
    (tmp_path / "l.txt").write_text("Clara", encoding="utf-8")
    p = Project(import_txt(tmp_path / "l.txt"), typed_profile())
    p.annotate(Target("b1", 0, 5), "person-mention", {"ref": "#clara"})
    save_project(p, tmp_path / "p")
    reopened = open_project(tmp_path / "p")
    assert reopened.profile.rules == typed_profile().rules
    reopened.generate_tei()
    assert 'type="person" ref="#clara">Clara</rs>' in reopened.tei.to_string()
    assert reopened.validate_tei().conforms
