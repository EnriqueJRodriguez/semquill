"""Check the relative links of the current documentation.

    python tools/check_links.py          # list broken links (exit 1 if any)

A link is broken when its target (without the #fragment) does not exist or lies outside
the root. Links with a scheme (https:, mailto:) and pure #fragments are not checked.
Folders listed one per line in ``tools/check_links.exclude``, if that file exists, are
not checked.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LINK = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)|<img [^>]*src=\"([^\"]+)\"")


def links(path: Path) -> list[str]:
    text = re.sub(r"```.*?```", "", path.read_text(encoding="utf-8"), flags=re.S)
    return [m.group(1) or m.group(2) for m in LINK.finditer(text)]


def is_external(target: str) -> bool:
    return bool(re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target)) or target.startswith("#")


def broken_links(files: list[Path], root: Path) -> list[str]:
    root = root.resolve()
    problems = []
    for path in files:
        for target in links(path):
            if is_external(target):
                continue
            resolved = (path.parent / target.split("#", 1)[0]).resolve()
            if not resolved.is_relative_to(root) or not resolved.exists():
                problems.append(f"{path.relative_to(root).as_posix()}: {target}")
    return problems


# Directories of a working copy that are not distributed material (environments, builds).
NOT_DISTRIBUTED = {".git", ".venv", "venv", "build", "dist", ".pytest_cache", "__pycache__"}


def current_documents(root: Path = ROOT) -> list[Path]:
    """The Markdown files under version control, except the excluded folders.

    Outside a Git working copy (an unpacked source archive, e.g. a Zenodo deposit) every
    Markdown file is taken, except those in local environments and build directories.
    """
    try:
        git = subprocess.run(["git", "-c", "core.quotePath=false", "ls-files", "--", "*.md"], cwd=root,
                             capture_output=True)
    except OSError:  # Git not installed
        git = None
    if git is not None and git.returncode == 0:
        tracked = git.stdout.decode("utf-8").splitlines()
    else:
        tracked = [p.relative_to(root).as_posix() for p in root.rglob("*.md")
                   if not NOT_DISTRIBUTED & set(p.relative_to(root).parts[:-1])
                   and not any(part.endswith(".egg-info") for part in p.relative_to(root).parts)]
    skipped = excluded(root)
    return [root / rel for rel in sorted(tracked) if rel and not rel.startswith(skipped)]


def excluded(root: Path = ROOT) -> tuple[str, ...]:
    """Folder prefixes listed in tools/check_links.exclude (none if the file is absent)."""
    path = root / "tools" / "check_links.exclude"
    if not path.is_file():
        return ()
    lines = path.read_text(encoding="utf-8").splitlines()
    return tuple(line.strip().rstrip("/") + "/" for line in lines
                 if line.strip() and not line.startswith("#"))


def main() -> int:
    problems = broken_links(current_documents(), ROOT)
    for problem in problems:
        print("broken link:", problem)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
