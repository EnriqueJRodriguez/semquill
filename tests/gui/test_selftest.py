"""The installation self-test passes on the source tree (and reports failures)."""

import json
from pathlib import Path

from semquill.gui import selftest


def test_self_test_passes(qapp, tmp_path):
    report = tmp_path / "report.json"
    assert selftest.run(qapp, report) == 0
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["ok"] is True and data["frozen"] is False
    assert len(data["steps"]) == 18
    assert data["steps"][0].startswith("identity: SemQuill 0.1.0")
    assert any("Child relation mapped" in step for step in data["steps"])
    assert "no legacy option" in data["steps"][1]


def test_self_test_reports_failure(qapp, tmp_path):
    report = tmp_path / "report.json"
    assert selftest.run(qapp, report, example=tmp_path / "missing") == 1
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["ok"] is False and "error" in data


def test_examples_are_found_without_a_source_tree(tmp_path, monkeypatch):
    """A non-editable installation: the package is in site-packages, no source tree."""
    site = tmp_path / "venv" / "Lib" / "site-packages" / "semquill" / "gui"
    monkeypatch.setattr(selftest, "__file__", str(site / "selftest.py"))
    checkout = tmp_path / "checkout"
    (checkout / "examples").mkdir(parents=True)
    monkeypatch.chdir(checkout)
    assert selftest.example_dir() == checkout / "examples"


def test_the_source_tree_examples_come_first(tmp_path, monkeypatch):
    """A source checkout (editable installation): its own examples, whatever the cwd."""
    checkout = tmp_path / "checkout"
    (checkout / "examples").mkdir(parents=True)
    monkeypatch.setattr(selftest, "__file__", str(checkout / "src" / "semquill" / "gui" / "selftest.py"))
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "examples").mkdir(parents=True)
    monkeypatch.chdir(elsewhere)
    assert selftest.example_dir() == checkout / "examples"
