# PyInstaller spec for the portable Windows distribution (one-directory build).
# Build through packaging/build_windows.py, which also adds the examples and documents,
# runs the installation self-test and creates the zip archive.
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
)

ROOT = Path(SPECPATH).parent  # noqa: F821 (provided by PyInstaller)
sys.path.insert(0, str(ROOT / "src"))
from semquill import __version__  # noqa: E402  (the single source of the version)
from semquill.gui.branding import AUTHOR, LICENCE, NAME, SUBTITLE  # noqa: E402

numbers = tuple(int(n) for n in __version__.split(".")) + (0,) * (4 - len(__version__.split(".")))
dotted = ".".join(str(n) for n in numbers)
version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
    kids=[
        StringFileInfo([StringTable("040904B0", [
            StringStruct("ProductName", NAME),
            StringStruct("FileDescription", f"{NAME} — {SUBTITLE}"),
            StringStruct("FileVersion", dotted),
            StringStruct("ProductVersion", dotted),
            StringStruct("InternalName", NAME),
            StringStruct("OriginalFilename", f"{NAME}.exe"),
            StringStruct("LegalCopyright", f"© 2026 {AUTHOR}. {LICENCE}."),
        ])]),
        VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),
    ],
)

datas = (
    collect_data_files("semquill")  # built-in profiles, schemas, icon and logo
    + collect_data_files("pyshacl")      # SHACL/SHACL-SHACL assets
    + collect_data_files("rdflib")
    + copy_metadata("rdflib")
    + copy_metadata("pyshacl")
    + copy_metadata("owlrl")
)
hiddenimports = (
    collect_submodules("semquill")
    + collect_submodules("pyshacl")
    + collect_submodules("rdflib.plugins")
)

a = Analysis(  # noqa: F821
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT / "src")],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "pytest", "_pytest", "PyInstaller", "IPython", "matplotlib"],
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=NAME,
    console=False,  # desktop application: no console window
    icon=str(ROOT / "assets" / "branding" / "semquill.ico"),
    version=version_info,
    upx=False,
)
coll = COLLECT(  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    upx=False,
    name=NAME,
)
