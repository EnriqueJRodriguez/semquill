"""Build the portable Windows distribution.

    python packaging/build_windows.py

Steps: PyInstaller one-directory build (packaging/semquill.spec: icon and Windows version
resource) -> add README, LICENSE, NOTICE, the user documentation, the SemQuill graphic
resources, the reusable configurations, and the examples -> add the licence
texts of the bundled software (licenses/) -> check that every relative link
of the distributed documents resolves inside the distribution -> run the frozen
application's installation self-test -> dist/SemQuill-<version>-win64.zip.

Use the pinned environment in packaging/requirements-windows.txt for
reproducible builds. Output goes to build/ and dist/ (both git-ignored).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from semquill.gui.branding import NAME, REPOSITORY  # noqa: E402

DIST = ROOT / "dist"
APP_DIR = DIST / NAME


def version() -> str:
    from semquill import __version__

    return __version__


def build() -> None:
    subprocess.run(
        [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
         "--distpath", str(DIST), "--workpath", str(ROOT / "build" / "pyinstaller"),
         str(ROOT / "packaging" / "semquill.spec")],
        check=True, cwd=ROOT,
    )


# Self-contained examples shipped with the application.
DISTRIBUTED_EXAMPLES = ("d93", "d77", "publications", "prosopography")
# User documentation linked from the README (development records are not distributed).
DISTRIBUTED_DOCS = ("user-guide.md", "technical-reference.md", "mckg-resources.md", "specification.md",
                    "tei-profile-capabilities.md")
# Canonical resources the examples and documents refer to, kept at their repository paths
# so that the same relative links work in the repository and in the distribution.
DISTRIBUTED_TREES = ("configurations",)
# Graphic resources (the approved reference PNG stays in the repository only).
BRANDING = ROOT / "assets" / "branding"
BRANDING_EXCLUDED = ("semquill-logo-reference.png",)


# Root documents: required, and optional ones (release metadata, when present).
ROOT_DOCUMENTS = ("README.md", "LICENSE", "NOTICE.md")
OPTIONAL_ROOT_DOCUMENTS = ("CHANGELOG.md", "CITATION.cff")


def add_documents() -> None:
    for name in ROOT_DOCUMENTS:
        shutil.copy2(ROOT / name, APP_DIR / name)
    for name in OPTIONAL_ROOT_DOCUMENTS:
        if (ROOT / name).exists():
            shutil.copy2(ROOT / name, APP_DIR / name)
    (APP_DIR / "docs").mkdir(parents=True, exist_ok=True)
    for name in DISTRIBUTED_DOCS:
        shutil.copy2(ROOT / "docs" / name, APP_DIR / "docs" / name)
    for tree in DISTRIBUTED_TREES:
        shutil.rmtree(APP_DIR / tree, ignore_errors=True)
        shutil.copytree(ROOT / tree, APP_DIR / tree)
    branding = APP_DIR / "assets" / "branding"
    shutil.rmtree(branding, ignore_errors=True)
    branding.mkdir(parents=True)
    for path in sorted(BRANDING.iterdir()):
        if path.is_file() and path.name not in BRANDING_EXCLUDED:
            shutil.copy2(path, branding / path.name)
    (APP_DIR / "examples").mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / "examples" / "README.md", APP_DIR / "examples" / "README.md")
    for example in DISTRIBUTED_EXAMPLES:
        target = APP_DIR / "examples" / example
        shutil.rmtree(target, ignore_errors=True)
        shutil.copytree(ROOT / "examples" / example, target)
    for document in sorted(APP_DIR.rglob("*.md")):
        link_to_repository(document)


# Licence texts of the bundled software (see NOTICE.md): the CPython licence (with its
# third-party notices), the licence files of every distribution the application bundles
# (its runtime dependencies, PySide6/Qt, and PyInstaller for the bootloader) and the
# LGPL-3.0/GPL-3.0 texts under which Qt and PySide6 are used (the wheels do not ship them),
# the notices of Qt's own third-party components and the Microsoft runtime notice
# (packaging/licenses/).
LICENCE_FILE = re.compile(r"(licen[cs]e|copying|notice|authors)", re.I)
BUNDLED_ROOTS = ("semquill", "PySide6", "pyinstaller")


def bundled_distributions() -> list:
    """The installed distributions bundled in the executable: the requirements of
    semquill (with the gui extra) and of PySide6, transitively, PyInstaller, and every
    package of the pinned build environment (requirements-windows.txt)."""
    from importlib.metadata import PackageNotFoundError, distribution

    def key(name: str) -> str:
        return re.sub(r"[-_.]+", "-", name).lower()

    found: dict[str, object] = {}
    pinned = (ROOT / "packaging" / "requirements-windows.txt").read_text(encoding="utf-8")
    pending = list(BUNDLED_ROOTS) + re.findall(r"^([A-Za-z0-9._-]+)==", pinned, re.M)
    while pending:
        name = pending.pop()
        if key(name) in found:
            continue
        try:
            dist = distribution(name)
        except PackageNotFoundError:
            continue
        found[key(name)] = dist
        for requirement in dist.requires or []:
            marker = requirement.partition(";")[2]
            if "extra" in marker and not (key(name) == "semquill" and "gui" in marker):
                continue
            pending.append(re.match(r"[A-Za-z0-9._-]+", requirement).group(0))
    return [found[k] for k in sorted(found)]


def add_licences() -> None:
    target = APP_DIR / "licenses"
    shutil.rmtree(target, ignore_errors=True)
    # Qt (LGPL/GPL texts, notices of Qt's third-party components) and Microsoft runtime.
    shutil.copytree(ROOT / "packaging" / "licenses", target)
    (target / "Python").mkdir()
    shutil.copy2(Path(sys.base_prefix) / "LICENSE.txt", target / "Python" / "LICENSE.txt")
    for dist in bundled_distributions():
        name = f"{dist.metadata['Name']}-{dist.version}"
        for file in dist.files or []:
            if LICENCE_FILE.search(file.name) and not file.name.endswith((".py", ".pyc")):
                source = Path(dist.locate_file(file))
                if source.is_file():
                    (target / name).mkdir(exist_ok=True)
                    shutil.copy2(source, target / name / file.name)


def link_to_repository(document: Path) -> None:
    """Point links to repository material that is not distributed at the repository itself.

    The distribution mirrors the repository layout, so a relative link either resolves
    inside the distribution or names a repository file that is not distributed (for
    example the evaluation material); only the latter are rewritten.
    """
    sys.path.insert(0, str(ROOT / "tools"))
    from check_links import LINK, is_external

    source = ROOT / document.relative_to(APP_DIR)

    def rewrite(match: re.Match) -> str:
        target = match.group(1) or match.group(2)
        path, _, fragment = target.partition("#")
        if is_external(target) or (document.parent / path).resolve().exists():
            return match.group(0)
        in_repository = (source.parent / path).resolve()
        if not in_repository.is_relative_to(ROOT) or not in_repository.exists():
            return match.group(0)  # reported by the link check
        url = f"{REPOSITORY}/blob/main/{in_repository.relative_to(ROOT).as_posix()}"
        url += f"#{fragment}" if fragment else ""
        return match.group(0).replace(f"({target}", f"({url}", 1)

    text = document.read_text(encoding="utf-8")
    new = LINK.sub(rewrite, text)
    if new != text:
        document.write_text(new, encoding="utf-8", newline="")


def broken_links(root: Path) -> list[str]:
    """Relative Markdown links of the distributed documents that do not resolve under root."""
    sys.path.insert(0, str(ROOT / "tools"))
    from check_links import broken_links as check

    return check(sorted(root.rglob("*.md")), root)


def self_test() -> dict:
    """Run the frozen executable without any Python on PATH."""
    report = ROOT / "build" / "self-test-report.json"
    report.unlink(missing_ok=True)
    env = {key: value for key, value in os.environ.items()
           if not key.upper().startswith(("PYTHON", "VIRTUAL_ENV", "QT_"))}
    system_root = env.get("SYSTEMROOT", r"C:\Windows")
    env["PATH"] = os.pathsep.join([str(Path(system_root) / "System32"), system_root])
    exe = APP_DIR / f"{NAME}.exe"
    result = subprocess.run([str(exe), "--self-test", str(report)], env=env, cwd=APP_DIR.parent,
                            timeout=300)
    data = json.loads(report.read_text(encoding="utf-8")) if report.exists() else {"ok": False}
    if result.returncode != 0 or not data.get("ok") or not data.get("frozen"):
        raise SystemExit(f"self-test FAILED (exit {result.returncode}):\n{json.dumps(data, indent=2)}")
    return data


def archive() -> Path:
    base = DIST / f"{NAME}-{version()}-win64"
    return Path(shutil.make_archive(str(base), "zip", root_dir=DIST, base_dir=NAME))


def main() -> int:
    if sys.platform != "win32":
        raise SystemExit("The Windows distribution must be built on Windows.")
    build()
    add_documents()
    add_licences()
    broken = broken_links(APP_DIR)
    if broken:
        raise SystemExit("broken links in the distribution: " + "; ".join(broken))
    data = self_test()
    print("self-test passed:", ", ".join(data["steps"]))
    print("distribution:", APP_DIR)
    print("archive:", archive())
    return 0


if __name__ == "__main__":
    sys.exit(main())
