"""GUI tests: run offscreen, skipped entirely when PySide6 is not installed."""

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from semquill.domain.annotation import Target  # noqa: E402

DATA = Path(__file__).parents[1] / "competency" / "data"


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(qapp):
    from semquill.gui.main_window import MainWindow

    w = MainWindow(interactive=False)
    yield w
    w.dirty = False
    w.close()
    w.deleteLater()


def select(window, block_index: int, text: str, occurrence: int = 0):
    """Select ``text`` in the source view (through Qt positions)."""
    block = window.project.source.blocks[block_index]
    start = -1
    for _ in range(occurrence + 1):
        start = block.text.index(text, start + 1)
    window.source_view.select_target(Target(block.id, start, start + len(text)))
    return Target(block.id, start, start + len(text))


@pytest.fixture
def lorca(window, tmp_path):
    """Window with the Lorca birth-date text imported (copied to tmp)."""
    path = tmp_path / "lorca.txt"
    path.write_bytes((DATA / "lorca_birth.txt").read_bytes())
    window.new_project_from_txt(path)
    assert window.messages == []
    return window
