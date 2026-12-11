"""SHACL shapes graph: an authoritative, user-supplied project input."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from rdflib import Graph

# Relative IRIs in a shapes file resolve against this fixed base, so the
# parsed graph does not depend on where the file or project directory lives.
SHAPES_BASE = "https://shapes.invalid/"


class ShapesError(ValueError):
    """A shapes file cannot be read or parsed."""


@dataclass(frozen=True, eq=False)
class ShapesGraph:
    graph: Graph
    data: bytes  # original Turtle bytes, preserved verbatim
    checksum: str  # "sha256:<hex>" of ``data``
    origin: str  # file name the shapes were imported from

    @classmethod
    def from_bytes(cls, data: bytes, origin: str) -> ShapesGraph:
        graph = Graph()
        try:
            graph.parse(data=data, format="turtle", publicID=SHAPES_BASE)
        except Exception as exc:  # rdflib raises various parser-specific errors
            raise ShapesError(f"{origin}: malformed Turtle ({exc})") from exc
        return cls(graph, data, f"sha256:{hashlib.sha256(data).hexdigest()}", origin)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, ShapesGraph) and (self.checksum, self.origin) == (
            other.checksum,
            other.origin,
        )

    def __hash__(self) -> int:
        return hash((self.checksum, self.origin))


def load_shapes(path: str | Path) -> ShapesGraph:
    path = Path(path)
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise ShapesError(f"cannot read shapes file {path}: {exc}") from exc
    return ShapesGraph.from_bytes(data, path.name)
