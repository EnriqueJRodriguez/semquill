import subprocess
import sys

import semquill

# Run in a fresh interpreter: GUI tests in the same session load PySide6,
# so checking this process's sys.modules would be order-dependent.
_CHECK = """
import importlib, pkgutil, sys
import semquill
for mod in pkgutil.walk_packages(semquill.__path__, "semquill."):
    if mod.name != "semquill.gui" and not mod.name.startswith("semquill.gui."):
        importlib.import_module(mod.name)
qt = sorted(m for m in sys.modules if m.startswith(("PySide6", "shiboken6")))
print("QT:" + ",".join(qt))
"""


def test_package_importable():
    assert semquill.__version__


def test_core_does_not_import_qt():
    """Core packages must work headless."""
    out = subprocess.run(
        [sys.executable, "-c", _CHECK], capture_output=True, text=True, check=True
    ).stdout
    assert out.strip() == "QT:", out
