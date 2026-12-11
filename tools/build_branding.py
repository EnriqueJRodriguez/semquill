"""Render the SemQuill raster resources from the canonical SVGs in assets/branding/.

    python tools/build_branding.py          # write
    python tools/build_branding.py --check  # verify, write nothing

Outputs (generated, never hand-edited):
- assets/branding/semquill-logo.png, semquill-logo-dark.png, semquill-symbol.png;
- assets/branding/semquill.ico: 16, 24, 32 and 48 px from semquill-symbol-small.svg
  (heavier strokes, fewer edges), 64, 128 and 256 px from semquill-symbol.svg;
- src/semquill/gui/resources/: the icon and the logo used by the application at run time.

Rendering uses Qt SVG (PySide6), already a dependency of the desktop application.
"""

from __future__ import annotations

import os
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage, QPainter  # noqa: E402
from PySide6.QtSvg import QSvgRenderer  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
BRANDING = ROOT / "assets" / "branding"
RUNTIME = ROOT / "src" / "semquill" / "gui" / "resources"
ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)
SMALL_MAX = 48


def render(svg: Path, width: int, height: int) -> bytes:
    renderer = QSvgRenderer(str(svg))
    if not renderer.isValid():
        raise SystemExit(f"invalid SVG: {svg}")
    image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    renderer.render(painter, QRectF(0, 0, width, height))
    painter.end()
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(data)


def ico(images: list[tuple[int, bytes]]) -> bytes:
    """A Windows icon whose entries are PNG images (supported since Windows Vista)."""
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = len(header) + 16 * len(images)
    entries, blobs = b"", b""
    for size, png in images:
        dim = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(png), offset)
        blobs += png
        offset += len(png)
    return header + entries + blobs


def outputs() -> dict[Path, bytes]:
    logo = render(BRANDING / "semquill-logo.svg", 1192, 1110)
    icon = ico([(s, render(BRANDING / ("semquill-symbol-small.svg" if s <= SMALL_MAX else "semquill-symbol.svg"), s, s))
                for s in ICON_SIZES])
    return {
        BRANDING / "semquill-logo.png": logo,
        BRANDING / "semquill-logo-dark.png": render(BRANDING / "semquill-logo-dark.svg", 1192, 1110),
        BRANDING / "semquill-symbol.png": render(BRANDING / "semquill-symbol.svg", 512, 512),
        BRANDING / "semquill.ico": icon,
        RUNTIME / "semquill.ico": icon,
        RUNTIME / "semquill-logo.png": render(BRANDING / "semquill-logo.svg", 596, 555),
    }


def main(argv: list[str]) -> int:
    QGuiApplication.instance() or QGuiApplication([])
    check = "--check" in argv
    stale = []
    for path, data in outputs().items():
        if check:
            if not path.exists() or path.read_bytes() != data:
                stale.append(path.relative_to(ROOT).as_posix())
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    for name in stale:
        print("out of date:", name)
    return 1 if stale else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
