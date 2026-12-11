"""Frozen-application entry point used by the PyInstaller spec."""

import sys

from semquill.gui.app import main

if __name__ == "__main__":
    sys.exit(main())
