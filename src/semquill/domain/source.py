"""Format-independent, immutable source document model."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class BlockType(StrEnum):
    PARAGRAPH = "paragraph"
    HEADING = "heading"
    LIST_ITEM = "list_item"


@dataclass(frozen=True, slots=True)
class Block:
    id: str
    type: BlockType
    text: str
    order: int
    source_locator: str | None = None


@dataclass(frozen=True, slots=True)
class SourceDocument:
    """An imported document. Immutable: corrections live in annotations, not here."""

    id: str
    original_file: str
    media_type: str
    importer_id: str
    importer_version: str
    checksum: str
    blocks: tuple[Block, ...]

    def __post_init__(self) -> None:
        ids = [b.id for b in self.blocks]
        if len(ids) != len(set(ids)):
            raise ValueError("block ids must be unique")
        orders = [b.order for b in self.blocks]
        if orders != sorted(orders) or len(orders) != len(set(orders)):
            raise ValueError("blocks must be stored in strictly increasing order")

    def block(self, block_id: str) -> Block:
        for b in self.blocks:
            if b.id == block_id:
                return b
        raise KeyError(block_id)
