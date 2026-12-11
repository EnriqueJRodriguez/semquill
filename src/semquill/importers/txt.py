"""Plain-text importer: blank-line separated paragraphs -> SourceDocument."""

from __future__ import annotations

import hashlib
from pathlib import Path

from semquill.domain.source import Block, BlockType, SourceDocument

IMPORTER_ID = "txt"
IMPORTER_VERSION = "1"
MEDIA_TYPE = "text/plain"


class SourceImportError(ValueError):
    """The input file cannot be converted into a SourceDocument."""


def import_txt(path: str | Path) -> SourceDocument:
    """Read a UTF-8 text file without modifying it.

    Paragraphs are maximal runs of non-blank lines. Line endings inside a
    paragraph are normalised to ``\n``; all other characters are kept as-is.
    The checksum is computed over the original bytes.
    """
    path = Path(path)
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise SourceImportError(f"{path.name} is not valid UTF-8: {exc}") from exc

    digest = hashlib.sha256(raw).hexdigest()
    return SourceDocument(
        id=f"doc-{digest[:16]}",
        original_file=str(path),
        media_type=MEDIA_TYPE,
        importer_id=IMPORTER_ID,
        importer_version=IMPORTER_VERSION,
        checksum=f"sha256:{digest}",
        blocks=tuple(_paragraphs(text)),
    )


def _paragraphs(text: str):
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    current: list[str] = []
    first_line = 0
    order = 0
    for lineno, line in enumerate(lines + [""], start=1):
        if line.strip():
            if not current:
                first_line = lineno
            current.append(line)
        elif current:
            order += 1
            yield Block(
                id=f"b{order}",
                type=BlockType.PARAGRAPH,
                text="\n".join(current),
                order=order - 1,
                source_locator=f"lines {first_line}-{lineno - 1}",
            )
            current = []
