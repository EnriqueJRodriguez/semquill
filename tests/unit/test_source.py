import dataclasses

import pytest

from semquill.domain.source import Block, BlockType, SourceDocument


def _doc(blocks):
    return SourceDocument("d", "f.txt", "text/plain", "txt", "1", "sha256:0", tuple(blocks))


def test_source_and_blocks_are_immutable(source):
    with pytest.raises(dataclasses.FrozenInstanceError):
        source.checksum = "x"
    with pytest.raises(dataclasses.FrozenInstanceError):
        source.blocks[0].text = "changed"
    assert isinstance(source.blocks, tuple)


def test_block_lookup(source):
    assert source.block("b2").text == "London, 1843."
    with pytest.raises(KeyError):
        source.block("nope")


def test_rejects_duplicate_block_ids():
    with pytest.raises(ValueError):
        _doc([Block("b1", BlockType.PARAGRAPH, "a", 0), Block("b1", BlockType.PARAGRAPH, "b", 1)])


def test_rejects_out_of_order_blocks():
    with pytest.raises(ValueError):
        _doc([Block("b1", BlockType.PARAGRAPH, "a", 1), Block("b2", BlockType.PARAGRAPH, "b", 0)])
