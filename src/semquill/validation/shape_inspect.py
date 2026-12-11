"""Inspect the SHACL shape responsible for a validation result.

The ``sh:sourceShape`` term reported by pySHACL (an IRI or a blank node) is
resolved *by identity* in the loaded shapes graph; nothing is matched by
name or guessed. The description contains the shape's own triples, nested
blank-node structures (e.g. ``sh:or`` lists) and the triples of shapes that
reference it, serialised as Turtle. This is a graph-derived representation:
after RDF parsing the original Turtle text (comments, layout, prefixes used)
is not recoverable, and the snippet says so.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from rdflib import SH, BNode, Graph, Literal, URIRef
from rdflib.term import Node

GRAPH_DERIVED_NOTE = (
    "Derived from the loaded shapes graph; layout, comments and prefixes may "
    "differ from the original Turtle file."
)
_MAX_DEPTH = 6  # nested blank-node structures shown below the shape


@dataclass(frozen=True)
class ShapeDescription:
    term: Node | None  # the sh:sourceShape term as reported, preserved
    identifier: str  # readable form of ``term``
    resolved: bool  # the term was found in the loaded shapes graph
    turtle: str = ""  # graph-derived snippet (empty when unresolved)
    parents: tuple[str, ...] = ()  # shapes referencing this one
    parameters: dict[URIRef, tuple[Node, ...]] = field(default_factory=dict)

    @property
    def is_blank_node(self) -> bool:
        return isinstance(self.term, BNode)

    def parameter(self, predicate: URIRef) -> Node | None:
        """The single value of a constraint parameter; None if absent or ambiguous."""
        values = self.parameters.get(predicate, ())
        return values[0] if len(values) == 1 else None


def short(term: Node | None, graph: Graph | None = None) -> str:
    """Compact, unambiguous display form of an RDF term."""
    if term is None:
        return ""
    if isinstance(term, URIRef):
        if graph is not None:
            try:
                prefix, _ns, local = graph.namespace_manager.compute_qname(term, generate=False)
                if local:
                    return f"{prefix}:{local}" if prefix else f":{local}"
            except Exception:  # no declared prefix covers this IRI
                pass
        return f"<{term}>"
    if isinstance(term, BNode):
        return f"_:{term}"
    if isinstance(term, Literal):
        return term.n3(graph.namespace_manager if graph is not None else None)
    return str(term)


def describe_shape(shapes: Graph, shape: Node | None) -> ShapeDescription:
    if shape is None:
        return ShapeDescription(None, "(no source shape reported)", False)
    identifier = short(shape, shapes) + (" (blank node)" if isinstance(shape, BNode) else "")
    own = list(shapes.predicate_objects(shape))
    if not own:
        return ShapeDescription(shape, identifier, False)

    snippet = Graph()
    for prefix, namespace in shapes.namespaces():
        snippet.bind(prefix, namespace, override=True, replace=True)
    _copy_closure(shapes, shape, snippet, set(), 0)
    parents = []
    for parent, predicate in shapes.subject_predicates(shape):
        snippet.add((parent, predicate, shape))
        parents.append(f"{short(parent, shapes)} ({short(predicate, shapes)})")

    parameters: dict[URIRef, tuple[Node, ...]] = {}
    for predicate, value in own:
        if isinstance(predicate, URIRef) and predicate.startswith(str(SH)):
            parameters[predicate] = parameters.get(predicate, ()) + (value,)
    return ShapeDescription(shape, identifier, True, _turtle(snippet),
                            tuple(sorted(parents)), parameters)


def _copy_closure(src: Graph, node: Node, dst: Graph, seen: set, depth: int) -> None:
    if node in seen or depth > _MAX_DEPTH:
        return
    seen.add(node)
    for predicate, value in src.predicate_objects(node):
        dst.add((node, predicate, value))
        if isinstance(value, BNode):  # anonymous structure owned by this shape
            _copy_closure(src, value, dst, seen, depth + 1)


def _turtle(graph: Graph) -> str:
    text = graph.serialize(format="turtle")
    lines = [line for line in text.splitlines() if not line.startswith("@prefix")]
    return "\n".join(lines).strip()
