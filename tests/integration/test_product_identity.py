"""Current documentation and packaging: name, version source, links."""

import re
import sys
import tomllib
from pathlib import Path

import pytest

import semquill

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import check_links  # noqa: E402



def test_version_has_one_source():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["name"] == "semquill" and "version" not in project
    assert project["dynamic"] == ["version"]
    assert re.fullmatch(r"\d+\.\d+\.\d+", semquill.__version__)
    spec = (ROOT / "packaging" / "semquill.spec").read_text(encoding="utf-8")
    assert "from semquill import __version__" in spec and "0.1.0" not in spec


def test_current_documentation_links_resolve():
    assert check_links.broken_links(check_links.current_documents(), ROOT) == []


def test_documents_are_listed_outside_a_git_working_copy(tmp_path):
    """An unpacked source archive (no .git): Markdown files except environments and builds."""
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "check_links.exclude").write_text("# not checked\narchive\n",
                                                            encoding="utf-8")
    for rel in ("README.md", "docs/a.md", "archive/old.md", ".venv/x.md", "build/y.md",
                "src/semquill.egg-info/z.md"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("", encoding="utf-8")
    found = [p.relative_to(tmp_path).as_posix() for p in check_links.current_documents(tmp_path)]
    assert found == ["README.md", "docs/a.md"]


def test_link_check_detects_broken_links(tmp_path):
    (tmp_path / "a.md").write_text("[ok](b.md) [missing](c.md) [web](https://x.org) "
                                   '<img src="d.png">', encoding="utf-8")
    (tmp_path / "b.md").write_text("", encoding="utf-8")
    assert check_links.broken_links([tmp_path / "a.md"], tmp_path) == ["a.md: c.md", "a.md: d.png"]


def test_no_provisional_name_in_current_files():
    current = list(check_links.current_documents())
    current += list((ROOT / "src").rglob("*.py")) + list((ROOT / "packaging").glob("*"))
    current += [ROOT / "pyproject.toml", ROOT / "tools" / "build_examples.py",
                ROOT / "tools" / "build_profiles.py"]
    for path in current:
        if path.is_file() and path.suffix in (".py", ".md", ".spec", ".toml", ".txt"):
            text = path.read_text(encoding="utf-8")
            assert not re.search(r"eswc|tei[ _-]tool", text, re.I), path


def test_distribution_documents_link_inside_the_distribution(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    sys.path.insert(0, str(ROOT / "packaging"))
    import build_windows

    app = tmp_path / "SemQuill"
    app.mkdir()
    monkeypatch.setattr(build_windows, "APP_DIR", app)
    build_windows.add_documents()
    assert build_windows.broken_links(app) == []
    assert (app / "assets" / "branding" / "semquill-logo.png").exists()
    assert not (app / "assets" / "branding" / "semquill-logo-reference.png").exists()
    assert (app / "configurations" / "mckg" / "README.md").exists()
    assert not list(app.rglob("*.pdf"))
    readme = (app / "README.md").read_text(encoding="utf-8")
    assert "https://github.com/EnriqueJRodriguez/semquill/blob/main/evaluation/README.md" in readme


def test_distribution_carries_the_licence_texts(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    sys.path.insert(0, str(ROOT / "packaging"))
    import build_windows

    monkeypatch.setattr(build_windows, "APP_DIR", tmp_path)
    build_windows.add_licences()
    licences = tmp_path / "licenses"
    assert "PYTHON SOFTWARE FOUNDATION LICENSE" in (licences / "Python" / "LICENSE.txt").read_text(
        encoding="utf-8", errors="replace")
    assert "GNU LESSER GENERAL PUBLIC LICENSE" in (licences / "Qt" / "LGPL-3.0.txt").read_text(encoding="utf-8")
    assert "GNU GENERAL PUBLIC LICENSE" in (licences / "Qt" / "GPL-3.0.txt").read_text(encoding="utf-8")
    assert "PCRE2" in (licences / "Qt" / "third-party" / "qtcore-attribution-pcre2.txt").read_text(
        encoding="utf-8")
    assert (licences / "Qt" / "third-party" / "qt-attribution-llvmpipe.txt").exists()  # opengl32sw.dll
    assert "VCRUNTIME140.dll" in (licences / "Microsoft" / "Visual-C++-Runtime.txt").read_text(
        encoding="utf-8")
    bundled = {d.metadata["Name"].lower() for d in build_windows.bundled_distributions()}
    assert {"lxml", "rdflib", "pyshacl", "pyside6", "shiboken6"} <= bundled
    for name in ("lxml", "rdflib", "pyshacl"):
        assert list(licences.glob(f"{name}-*/*")), name
