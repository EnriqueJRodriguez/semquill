import pytest

from semquill.domain.source import Block, BlockType, SourceDocument


@pytest.fixture
def source() -> SourceDocument:
    return SourceDocument(
        id="doc-1",
        original_file="letter.txt",
        media_type="text/plain",
        importer_id="txt",
        importer_version="1",
        checksum="sha256:00",
        blocks=(
            Block("b1", BlockType.PARAGRAPH, "Ada Lovelace wrote to Charles Babbage.", 0),
            Block("b2", BlockType.PARAGRAPH, "London, 1843.", 1),
        ),
    )
