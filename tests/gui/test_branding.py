"""SemQuill identity: window title and icon, About dialog, graphic resources."""

import re
import struct
import subprocess
import sys
from pathlib import Path

from PySide6.QtGui import QImage

from semquill import __version__
from semquill.gui import branding
from semquill.gui.main_window import MainWindow

ROOT = Path(__file__).resolve().parents[2]
BRANDING = ROOT / "assets" / "branding"
ICON_SIZES = [16, 24, 32, 48, 64, 128, 256]


def test_window_is_identified_as_semquill(qapp):
    w = MainWindow(interactive=False)
    w.refresh()
    assert w.windowTitle() == "SemQuill"
    assert not w.windowIcon().isNull()
    sizes = sorted({s.width() for s in w.windowIcon().availableSizes()})
    assert sizes == ICON_SIZES


def test_about_dialog_shows_the_identity(qapp):
    w = MainWindow(interactive=False)
    menus = {a.text(): a.menu() for a in w.menuBar().actions()}
    assert [a.text() for a in menus["&Help"].actions()] == ["About SemQuill…"]
    about = w.show_about()
    text = about.text.text()
    for part in (f"SemQuill</b> {__version__}", "MIT License", "Enrique José Rodríguez Martín",
                 branding.REPOSITORY):
        assert part in text
    assert not about.logo.pixmap().isNull()  # the logo shows the subtitle and the tagline
    assert about.logo.accessibleDescription() == (
        "SemQuill — Semantic Annotation Studio. From textual evidence to structured knowledge.")
    assert about.windowTitle() == "About SemQuill"


def test_author_and_licence_come_from_the_licence_file():
    licence = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert licence.startswith("MIT License")
    assert f"Copyright (c) 2026 {branding.AUTHOR}" in licence


def test_graphic_resources_are_up_to_date():
    result = subprocess.run([sys.executable, str(ROOT / "tools" / "build_branding.py"), "--check"],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_svgs_are_vector_drawings_without_fonts_or_embedded_images():
    for name in ("semquill-logo.svg", "semquill-logo-dark.svg", "semquill-symbol.svg",
                 "semquill-symbol-small.svg"):
        svg = (BRANDING / name).read_text(encoding="utf-8")
        assert not re.search(r"<image|<text|font-family|@font-face|data:", svg), name
        assert svg.count("<path") > 5 and svg.count("<circle") == 9, name


def test_symbol_has_no_lettering():
    logo = (BRANDING / "semquill-logo.svg").read_text(encoding="utf-8")
    symbol = (BRANDING / "semquill-symbol.svg").read_text(encoding="utf-8")
    assert len(symbol) < len(logo) / 10  # the lettering outlines are only in the logo


def test_icon_holds_every_size_as_transparent_png():
    data = (BRANDING / "semquill.ico").read_bytes()
    assert data == (ROOT / "src" / "semquill" / "gui" / "resources" / "semquill.ico").read_bytes()
    reserved, kind, count = struct.unpack_from("<HHH", data)
    assert (reserved, kind, count) == (0, 1, len(ICON_SIZES))
    sizes = []
    for i in range(count):
        w, h, _, _, _, bpp, length, offset = struct.unpack_from("<BBBBHHII", data, 6 + 16 * i)
        png = data[offset:offset + length]
        assert png.startswith(b"\x89PNG") and bpp == 32
        image = QImage.fromData(png)
        assert image.hasAlphaChannel() and image.pixelColor(0, 0).alpha() == 0
        sizes.append(w or 256)
    assert sizes == ICON_SIZES


def test_rasters_are_transparent_and_not_clipped():
    for name, size in (("semquill-logo.png", (1192, 1110)), ("semquill-logo-dark.png", (1192, 1110)),
                       ("semquill-symbol.png", (512, 512))):
        image = QImage(str(BRANDING / name))
        assert (image.width(), image.height()) == size and image.hasAlphaChannel()
        border = [image.pixelColor(x, y).alpha()
                  for x in range(0, image.width(), 4) for y in (0, image.height() - 1)]
        border += [image.pixelColor(x, y).alpha()
                   for y in range(0, image.height(), 4) for x in (0, image.width() - 1)]
        assert max(border) == 0, name
