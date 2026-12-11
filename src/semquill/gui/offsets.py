"""Qt (UTF-16 code unit) <-> domain (Python code point) offset conversion.

Qt text positions count UTF-16 code units: characters outside the Basic
Multilingual Plane (e.g. emoji) occupy two. Domain annotation offsets are
Python ``str`` indices (code points). Every position crossing the GUI/core
boundary goes through these functions; Qt positions are never stored.

Pure Python on purpose: testable without a display or Qt.
"""

from __future__ import annotations

# Displayed as an in-paragraph line break by QTextDocument, one UTF-16 unit
# and one code point, so it can stand in for "\n" inside a source block
# without shifting any offset.
LINE_SEPARATOR = " "


def _units(ch: str) -> int:
    return 2 if ord(ch) > 0xFFFF else 1


def utf16_length(text: str) -> int:
    return sum(_units(ch) for ch in text)


def utf16_to_codepoint(text: str, position: int) -> int:
    """Code-point offset for a UTF-16 position in ``text``.

    Raises ValueError for positions outside the text or inside a surrogate pair.
    """
    if position < 0:
        raise ValueError(f"negative position {position}")
    units = 0
    for index, ch in enumerate(text):
        if units == position:
            return index
        units += _units(ch)
        if units > position:
            raise ValueError(f"position {position} splits a surrogate pair")
    if units == position:
        return len(text)
    raise ValueError(f"position {position} beyond text of {units} UTF-16 units")


def codepoint_to_utf16(text: str, offset: int) -> int:
    """UTF-16 position for a code-point offset in ``text``."""
    if not 0 <= offset <= len(text):
        raise ValueError(f"offset {offset} outside text of length {len(text)}")
    return utf16_length(text[:offset])


def display_text(block_text: str) -> str:
    """Text shown for one source block: same length, no paragraph breaks."""
    return block_text.replace("\n", LINE_SEPARATOR)
