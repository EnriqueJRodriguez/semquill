import hashlib

import pytest

from semquill.domain.source import BlockType
from semquill.importers.txt import SourceImportError, import_txt


@pytest.fixture
def txt(tmp_path):
    def make(content: bytes):
        p = tmp_path / "doc.txt"
        p.write_bytes(content)
        return p

    return make


def test_paragraphs_in_order_with_locators(txt):
    doc = import_txt(txt(b"First para\nline two.\n\n\nSecond.\n\nThird.\n"))
    assert [b.text for b in doc.blocks] == ["First para\nline two.", "Second.", "Third."]
    assert [b.order for b in doc.blocks] == [0, 1, 2]
    assert [b.id for b in doc.blocks] == ["b1", "b2", "b3"]
    assert all(b.type is BlockType.PARAGRAPH for b in doc.blocks)
    assert [b.source_locator for b in doc.blocks] == ["lines 1-2", "lines 5-5", "lines 7-7"]


def test_metadata_and_checksum_of_original_bytes(txt):
    raw = "Caf\u00e9 \u00e0 Paris\r\n\r\nFin".encode("utf-8")
    path = txt(raw)
    doc = import_txt(path)
    assert doc.checksum == "sha256:" + hashlib.sha256(raw).hexdigest()
    assert doc.media_type == "text/plain"
    assert doc.importer_id == "txt" and doc.importer_version == "1"
    assert doc.original_file == str(path)
    assert [b.text for b in doc.blocks] == ["Caf\u00e9 \u00e0 Paris", "Fin"]


def test_original_file_is_not_modified(txt):
    raw = b"\xef\xbb\xbfWith BOM\r\n\r\n  indented  \r\n"
    path = txt(raw)
    mtime = path.stat().st_mtime_ns
    doc = import_txt(path)
    assert path.read_bytes() == raw
    assert path.stat().st_mtime_ns == mtime
    assert [b.text for b in doc.blocks] == ["With BOM", "  indented  "]


def test_same_content_same_ids(txt, tmp_path):
    a = import_txt(txt(b"x\n\ny"))
    other = tmp_path / "other.txt"
    other.write_bytes(b"x\n\ny")
    b = import_txt(other)
    assert a.id == b.id
    assert a.blocks == b.blocks


def test_empty_file_has_no_blocks(txt):
    assert import_txt(txt(b"\n \n")).blocks == ()


def test_non_utf8_rejected(txt):
    with pytest.raises(SourceImportError):
        import_txt(txt(b"\xff\xfe\x00bad"))
