"""Desktop application entry point (``semquill`` / ``python -m semquill.gui``)."""

from __future__ import annotations

import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:  # pragma: no cover - depends on installation
        print("The GUI requires PySide6: pip install 'semquill[gui]'", file=sys.stderr)
        return 1

    from semquill import __version__
    from semquill.gui.branding import NAME, app_icon, set_windows_app_id

    set_windows_app_id()
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName(NAME)
    app.setApplicationVersion(__version__)
    app.setWindowIcon(app_icon())
    if "--self-test" in argv[1:]:
        from semquill.gui import selftest

        index = argv.index("--self-test")
        report = Path(argv[index + 1]) if len(argv) > index + 1 else Path("self-test-report.json")
        return selftest.run(app, report)

    from semquill.gui.main_window import MainWindow

    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
