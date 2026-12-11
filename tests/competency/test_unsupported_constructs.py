"""Unsupported TEI constructions cannot be configured accidentally.

A critical apparatus (<app> with <lem>/<rdg>) needs a multi-element
structure the generator does not implement. The editor does not offer it,
profile files and packages requesting it are rejected with an explicit
reason, no partial profile is activated, the project stays unchanged and no
TEI is generated. The same holds for an unknown construction identifier and
for an element/attribute combination the schema does not allow.
"""

import json
import os
import zipfile
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from semquill.domain.artifacts import Artifact, ArtifactState  # noqa: E402
from semquill.domain.profile import ProfileError  # noqa: E402
from semquill.gui.main_window import MainWindow  # noqa: E402
from semquill.profiles.loader import load_profile  # noqa: E402

EXAMPLE = Path(__file__).parents[2] / "tests" / "fixtures" / "legacy-correspondence-profile"
PACKAGE = EXAMPLE / "historical-correspondence.zip"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def researcher(qapp, tmp_path):
    letter = tmp_path / "letter.txt"
    letter.write_bytes((EXAMPLE / "letter.txt").read_bytes())
    w = MainWindow(interactive=False)
    w.new_project_from_txt(letter)
    yield w
    w.dirty = False
    w.close()


def variant(tmp_path, name, change):
    """The customised-profile package with ``change`` applied to its first annotation type."""
    with zipfile.ZipFile(PACKAGE) as zf:
        files = {n: zf.read(n) for n in zf.namelist()}
    data = json.loads(files["profile.json"])
    change(data["rules"][0])
    files["profile.json"] = json.dumps(data).encode()
    path = tmp_path / name
    with zipfile.ZipFile(path, "w") as zf:
        for n, content in files.items():
            zf.writestr(n, content)
    return path


APPARATUS = lambda r: r.update(id="variant", annotation_type="variant", label="Variant",  # noqa: E731
                               element="app", construction="apparatus")


@pytest.mark.parametrize("name, change, reason", [
    ("apparatus.zip", APPARATUS,
     "construction 'apparatus' is not supported (critical apparatus (<app> with <lem>/<rdg> "
     "readings) needs a multi-element structure"),
    ("unknown-construction.zip", lambda r: r.update(construction="footnote-anchor"),
     "construction 'footnote-anchor' is not supported"),
    ("app-as-span.zip", lambda r: r.update(element="app"),
     "<app> is not supported: critical apparatus"),
    ("when-on-placename.zip",
     lambda r: r.update(element="placeName", attributes={"when": {"required": False}}),
     "@when is not allowed on <placeName> by the schema (allowed: @ref)"),
])
def test_unsupported_profiles_are_rejected_without_side_effects(researcher, tmp_path, name,
                                                                change, reason):
    w = researcher
    package = variant(tmp_path, name, change)
    before = (w.project.profile, w.project.annotations, w.project.states.as_dict())
    assert not w.import_profile_package(package)
    assert reason in w.messages[-1]
    assert (w.project.profile, w.project.annotations, w.project.states.as_dict()) == before
    assert w.project.profile.id == "tei-minimal"  # nothing partially activated
    assert w.project.state(Artifact.TEI) is ArtifactState.MISSING  # no TEI generated
    combo = w.annotation_panel.type_combo
    assert not any("Variant" in combo.itemText(i) for i in range(combo.count()))


def test_editor_does_not_offer_the_apparatus(researcher):
    editor = researcher.profile_editor()
    assert "app" not in editor.available_elements()
    assert "critical apparatus" in editor.unavailable_elements()["app"]
    model = editor.construction_combo.model()
    index = editor.construction_combo.findData("apparatus")
    assert index >= 0 and not model.item(index).isEnabled()
    assert "multi-element structure" in model.item(index).toolTip()


def test_profile_file_requesting_apparatus_is_not_loaded_as_a_span(tmp_path):
    with zipfile.ZipFile(variant(tmp_path, "a.zip", APPARATUS)) as zf:
        zf.extractall(tmp_path / "unpacked")
    with pytest.raises(ProfileError, match="construction 'apparatus' is not supported"):
        load_profile(tmp_path / "unpacked" / "profile.json")
