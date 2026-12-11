"""Resource- and triple-level provenance of generated RDF.

Each record is one derivation: (RDF term or triple) <- mapping rule <- TEI
node (xml:id) <- annotation <- source span. A resource or triple may have
several derivations (several TEI nodes or rules); all are kept.

Resource provenance is queryable independently of triples, because a SHACL
violation about a *missing* property has no triple to trace.
"""

from __future__ import annotations

from dataclasses import dataclass

from rdflib.term import Node

from semquill.domain.annotation import Target

Triple = tuple[Node, Node, Node]


@dataclass(frozen=True, slots=True)
class ResourceProvenance:
    rdf_resource: Node
    mapping_rule_id: str
    tei_node_id: str
    annotation_id: str | None = None
    source_target: Target | None = None


@dataclass(frozen=True, slots=True)
class TripleProvenance:
    triple: Triple
    mapping_rule_id: str
    tei_node_id: str
    annotation_id: str | None = None
    source_target: Target | None = None
    # Relation triples (reference properties): the other end of the relation.
    target_tei_node_id: str | None = None
    target_annotation_id: str | None = None
    target_source_target: Target | None = None


class ProvenanceStore:
    def __init__(self) -> None:
        self._resources: dict[Node, list[ResourceProvenance]] = {}
        self._triples: dict[Triple, list[TripleProvenance]] = {}
        self._by_node: dict[str, list[ResourceProvenance | TripleProvenance]] = {}

    def add_resource(self, record: ResourceProvenance) -> None:
        self._add(self._resources.setdefault(record.rdf_resource, []), record)

    def add_triple(self, record: TripleProvenance) -> None:
        self._add(self._triples.setdefault(record.triple, []), record)

    def _add(self, bucket: list, record) -> None:
        if record not in bucket:  # identical derivations are recorded once
            bucket.append(record)
            self._by_node.setdefault(record.tei_node_id, []).append(record)

    # --- queries ------------------------------------------------------------
    def for_resource(self, resource: Node) -> tuple[ResourceProvenance, ...]:
        return tuple(self._resources.get(resource, ()))

    def for_triple(self, triple: Triple) -> tuple[TripleProvenance, ...]:
        return tuple(self._triples.get(triple, ()))

    def for_tei_node(self, xml_id: str) -> tuple[ResourceProvenance | TripleProvenance, ...]:
        return tuple(self._by_node.get(xml_id, ()))

    def rules_for_tei_node(self, xml_id: str) -> set[str]:
        """TEI node -> mapping rules that consumed it (FR-TRC-03)."""
        return {r.mapping_rule_id for r in self.for_tei_node(xml_id)}

    @property
    def resources(self) -> tuple[Node, ...]:
        return tuple(self._resources)

    @property
    def triples(self) -> tuple[Triple, ...]:
        return tuple(self._triples)

    def resource_records(self) -> tuple[ResourceProvenance, ...]:
        return tuple(r for bucket in self._resources.values() for r in bucket)

    def triple_records(self) -> tuple[TripleProvenance, ...]:
        return tuple(r for bucket in self._triples.values() for r in bucket)
