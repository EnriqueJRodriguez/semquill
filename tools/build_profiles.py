"""Build the profile packages under ``configurations/`` (deterministic), or check them.

Each ``configurations/<name>/profile.json`` is the master source of a profile. This tool copies the bundled schema it names next to it and builds
the installable package with the application's own ``export_package`` (which runs
``check_profile``). Examples ship copies of these packages, made by
``tools/build_examples.py``; nothing is edited by hand downstream.

Usage: ``python tools/build_profiles.py [--check]``
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from semquill.profiles.loader import BUILTIN_DIR, load_profile  # noqa: E402
from semquill.profiles.package import export_package  # noqa: E402

PROFILES = ROOT / "configurations"
# profile folder -> (bundled schema, package name)
CANONICAL = {
    "mckg": (BUILTIN_DIR / "values" / "tei_values.rng", "mckg-profile.zip"),
    "publications": (BUILTIN_DIR / "linked" / "tei_linked.rng", "publications-profile.zip"),
}


def outputs() -> dict[Path, bytes]:
    out: dict[Path, bytes] = {}
    with tempfile.TemporaryDirectory() as tmp:
        for name, (schema, package) in CANONICAL.items():
            folder = PROFILES / name
            if not (folder / "profile.json").is_file():
                continue
            out[folder / schema.name] = schema.read_bytes()
            work = Path(tmp) / name
            work.mkdir()
            shutil.copyfile(folder / "profile.json", work / "profile.json")
            shutil.copyfile(schema, work / schema.name)
            out[folder / package] = export_package(load_profile(work / "profile.json"),
                                                   work / package).read_bytes()
    return out


def main(argv: list[str]) -> int:
    check = "--check" in argv
    stale = []
    for path, data in outputs().items():
        if check:
            if not path.is_file() or path.read_bytes() != data:
                stale.append(path.relative_to(ROOT).as_posix())
        else:
            path.write_bytes(data)
            print("wrote", path.relative_to(ROOT).as_posix())
    if stale:
        print("out of date (run without --check):", *stale, sep="\n  ")
        return 1
    if check:
        print("Profile packages are up to date.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
