"""Product identity: name, icon, Windows application id and the About dialog."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QVBoxLayout, QWidget

from semquill import __version__

NAME = "SemQuill"
SUBTITLE = "Semantic Annotation Studio"
TAGLINE = "From textual evidence to structured knowledge."
AUTHOR = "Enrique José Rodríguez Martín"
LICENCE = "MIT License"
# The repository is to be renamed to "semquill"; the address is valid once it has been.
REPOSITORY = "https://github.com/EnriqueJRodriguez/semquill"
APP_USER_MODEL_ID = "SemQuill.SemQuill"

RESOURCES = Path(__file__).resolve().parent / "resources"
ICON_FILE = RESOURCES / "semquill.ico"
LOGO_FILE = RESOURCES / "semquill-logo.png"


def app_icon() -> QIcon:
    """The SemQuill symbol in every size of the Windows icon (empty if the file is missing)."""
    return QIcon(str(ICON_FILE))


def set_windows_app_id() -> None:
    """Group SemQuill's windows under its own taskbar entry and icon (Windows only)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except (AttributeError, OSError):  # pragma: no cover - depends on the Windows version
        pass


class AboutDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"About {NAME}")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 16)
        layout.setSpacing(10)
        self.logo = QLabel()
        self.logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pixmap = QPixmap(str(LOGO_FILE))
        # the logo carries the subtitle and the tagline; they are written out only without it
        identity = f"{NAME} — {SUBTITLE}. {TAGLINE}"
        if not pixmap.isNull():
            self.logo.setPixmap(pixmap.scaledToWidth(300, Qt.TransformationMode.SmoothTransformation))
            subtitle = ""
        else:
            subtitle = f"<p>{SUBTITLE}<br><i>{TAGLINE}</i></p>"
        self.logo.setAccessibleName(f"{NAME} logo")
        self.logo.setAccessibleDescription(identity)
        self.logo.setToolTip(identity)
        layout.addWidget(self.logo)
        self.text = QLabel(
            f"<p style='font-size: 12pt'><b>{NAME}</b> {__version__}</p>{subtitle}"
            f"<p>© 2026 {AUTHOR}<br>{LICENCE}</p>"
            f"<p><a href='{REPOSITORY}'>{REPOSITORY}</a></p>")
        self.text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.text.setTextFormat(Qt.TextFormat.RichText)
        self.text.setOpenExternalLinks(True)
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        layout.addWidget(self.text)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
