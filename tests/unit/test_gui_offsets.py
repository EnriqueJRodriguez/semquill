"""Qt UTF-16 <-> domain code-point offsets (pure Python, no display needed)."""

import pytest

from semquill.gui.offsets import (
    codepoint_to_utf16,
    display_text,
    utf16_length,
    utf16_to_codepoint,
)

ASCII = "Lorca was born."
ACCENTED = "Federico García Lorca nació"
EMOJI = "\U0001F600 Lorca \U0001F3AD Dalí"  # two non-BMP characters


@pytest.mark.parametrize("text", [ASCII, ACCENTED, EMOJI, "", "\U0001F600\U0001F600"])
def test_round_trip_every_codepoint_offset(text):
    for offset in range(len(text) + 1):
        assert utf16_to_codepoint(text, codepoint_to_utf16(text, offset)) == offset


def test_ascii_and_accented_are_identity():
    for text in (ASCII, ACCENTED):
        assert utf16_length(text) == len(text)
        for i in range(len(text) + 1):
            assert codepoint_to_utf16(text, i) == i


def test_non_bmp_shifts_positions():
    assert utf16_length(EMOJI) == len(EMOJI) + 2
    # before the first emoji
    assert utf16_to_codepoint(EMOJI, 0) == 0
    # "Lorca" after one emoji: code points 2..7, UTF-16 3..8
    start, end = EMOJI.index("Lorca"), EMOJI.index("Lorca") + 5
    assert (codepoint_to_utf16(EMOJI, start), codepoint_to_utf16(EMOJI, end)) == (3, 8)
    assert EMOJI[utf16_to_codepoint(EMOJI, 3):utf16_to_codepoint(EMOJI, 8)] == "Lorca"
    # "Dalí" after two emoji: shifted by two units
    d = EMOJI.index("Dalí")
    assert codepoint_to_utf16(EMOJI, d) == d + 2
    assert utf16_to_codepoint(EMOJI, utf16_length(EMOJI)) == len(EMOJI)


def test_invalid_positions_rejected():
    with pytest.raises(ValueError):
        utf16_to_codepoint(EMOJI, 1)  # inside the surrogate pair
    with pytest.raises(ValueError):
        utf16_to_codepoint(EMOJI, utf16_length(EMOJI) + 1)
    with pytest.raises(ValueError):
        utf16_to_codepoint(EMOJI, -1)
    with pytest.raises(ValueError):
        codepoint_to_utf16(EMOJI, len(EMOJI) + 1)


def test_display_text_keeps_length_and_offsets():
    text = "line one\nline \U0001F600 two"
    shown = display_text(text)
    assert "\n" not in shown and len(shown) == len(text)
    assert utf16_length(shown) == utf16_length(text)
