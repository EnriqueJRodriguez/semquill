"""Execute a SemanticMapping over a TEIDocument, producing RDF + provenance.

RDF is derived from TEI only. Links to annotations and source spans come
from the TEI document's own traceability maps (xml:id -> annotation -> span).
Graph and provenance are built in the same pass and are always consistent.

Relations (``reference`` properties): each pointer ``#xml:id`` in the
configured attribute names a target element of the document's ``<text>``; the
object is the RDF resource the same mapping assigns to that element (the
subject of every rule selecting it, which must be exactly one IRI). Targets
are resolved in one step from their own subject rules, never through their
references, so self-relations and cycles cannot loop. Invalid references raise
:class:`RelationError`; nothing is skipped silently.

Values read from contained elements (``PropertyRule.contained``, e.g. ``num/@value``
inside a price) are traced to the contained element that supplies them (its xml:id,
annotation and passage), under the rule that selected the containing element.
"""

from __future__ import annotations

from dataclasses import dataclass

from rdflib import RDF, Graph, Literal, URIRef
from rdflib.term import Node

from semquill.domain.mapping import MappingError, MappingRule, PropertyRule, SemanticMapping
from semquill.provenance.store import ProvenanceStore, ResourceProvenance, TripleProvenance
from semquill.tei.document import XML_ID, TEIDocument, documentary_text, regularised_form, tei

RELATION_ERRORS = ("external-reference", "broken-reference", "target-without-iri",
                   "ambiguous-target", "relation-not-allowed")


class MappingExecutionError(ValueError):
    """The mapping cannot produce valid RDF from this TEI document."""


class RelationError(MappingExecutionError):
    """A relation (reference property) cannot be resolved; ``kind`` is one of RELATION_ERRORS."""

    def __init__(self, kind: str, rule_id: str, tei_node_id: str, pointer: str, detail: str):
        self.kind, self.rule_id, self.tei_node_id, self.pointer = kind, rule_id, tei_node_id, pointer
        super().__init__(f"rule {rule_id!r}, TEI node {tei_node_id!r}, reference {pointer!r}: "
                         f"{detail} [{kind}]")


@dataclass(frozen=True)
class MappingResult:
    graph: Graph
    provenance: ProvenanceStore


def _selected(doc: TEIDocument, rule: MappingRule):
    # Selection: elements with this local name, in the TEI namespace, inside
    # <text> (the encoded document; the generated teiHeader is not mapped).
    for element in doc.root.iterfind(f".//{tei('text')}//{tei(rule.element)}"):
        if rule.match is None or rule.match.matches(element):
            yield element


def execute_mapping(doc: TEIDocument, mapping: SemanticMapping) -> MappingResult:
    graph = Graph(bind_namespaces="none")
    for prefix, iri in mapping.namespaces.items():
        graph.bind(prefix, iri, override=True, replace=True)
    provenance = ProvenanceStore()
    index = None  # xml:id -> element of <text>, built on the first reference

    for rule in mapping.rules:
        for element in _selected(doc, rule):
            xml_id = element.get(XML_ID)
            if not xml_id:
                raise MappingExecutionError(
                    f"rule {rule.id!r}: selected <{rule.element}> has no xml:id; "
                    "it cannot be traced"
                )
            trace = dict(
                mapping_rule_id=rule.id,
                tei_node_id=xml_id,
                annotation_id=doc.annotation_for_xml_id(xml_id),
                source_target=doc.source_target_for_xml_id(xml_id),
            )
            subject = _subject(rule, element, xml_id, mapping)
            provenance.add_resource(ResourceProvenance(subject, **trace))

            def emit(s: Node, p: Node, o: Node, origin: dict | None = None, **extra) -> None:
                triple = (s, p, o)
                graph.add(triple)
                provenance.add_triple(TripleProvenance(triple, **(origin or trace), **extra))

            for curie in rule.types:
                emit(subject, RDF.type, URIRef(mapping.expand(curie)))
            for prop in rule.properties:
                predicate = URIRef(mapping.expand(prop.predicate))
                if prop.source == "reference":
                    if index is None:
                        index = _index(doc)
                    for target_id, target, obj in _references(prop, element, rule, xml_id,
                                                              mapping, doc, index):
                        s, o = (obj, subject) if prop.inverse else (subject, obj)
                        emit(s, predicate, o, target_tei_node_id=target_id,
                             target_annotation_id=doc.annotation_for_xml_id(target_id),
                             target_source_target=doc.source_target_for_xml_id(target_id))
                    continue
                if prop.contained is not None:
                    for part in element.iterdescendants(tei(prop.contained)):
                        part_id = part.get(XML_ID)
                        value = _value(prop, part, rule, part_id or xml_id, mapping)
                        if value is None:
                            continue
                        origin = trace if not part_id else dict(
                            mapping_rule_id=rule.id, tei_node_id=part_id,
                            annotation_id=doc.annotation_for_xml_id(part_id),
                            source_target=doc.source_target_for_xml_id(part_id))
                        emit(subject, predicate, value, origin)
                    continue
                value = _value(prop, element, rule, xml_id, mapping)
                if value is not None:  # absent attribute -> no triple
                    emit(subject, predicate, value)

    return MappingResult(graph, provenance)


def _index(doc: TEIDocument) -> dict:
    return {el.get(XML_ID): el for el in doc.root.iterfind(f".//{tei('text')}//*")
            if el.get(XML_ID)}


def _references(prop: PropertyRule, element, rule: MappingRule, xml_id: str,
                mapping: SemanticMapping, doc: TEIDocument, index: dict):
    raw = element.get(prop.attribute)
    if raw is None:
        return  # no link stated -> no triple (a missing relation, reported by SHACL)
    for pointer in raw.split():
        if not pointer.startswith("#") or len(pointer) == 1:
            raise RelationError("external-reference", rule.id, xml_id, pointer,
                                "only '#xml:id' pointers to annotations of this document are "
                                "supported")
        target_id = pointer[1:]
        target = index.get(target_id)
        if target is None:
            raise RelationError("broken-reference", rule.id, xml_id, pointer,
                                "no element of the document has this xml:id")
        local = target.tag.rsplit("}", 1)[-1]
        if prop.targets and local not in prop.targets:
            raise RelationError("relation-not-allowed", rule.id, xml_id, pointer,
                                f"targets <{local}>, but the rule allows only "
                                + ", ".join(f"<{t}>" for t in prop.targets))
        identities = {
            _subject(r, target, target_id, mapping)
            for r in mapping.rules
            if r.element == local and (r.match is None or r.match.matches(target))
        }
        if not identities:
            raise RelationError("target-without-iri", rule.id, xml_id, pointer,
                                f"no rule of the mapping gives <{local}> {target_id!r} an RDF "
                                "identity")
        if len(identities) > 1:
            raise RelationError("ambiguous-target", rule.id, xml_id, pointer,
                                "the rules selecting the target give it several identities: "
                                + ", ".join(sorted(str(i) for i in identities)))
        (obj,) = identities
        yield target_id, target, obj


def _subject(rule: MappingRule, element, xml_id: str, mapping: SemanticMapping) -> URIRef:
    if rule.subject.source == "xml_id":
        iri = mapping.base + xml_id  # base presence is guaranteed by the mapping model
        return URIRef(iri)
    value = element.get(rule.subject.attribute)
    if value is None or not value.strip():
        raise MappingExecutionError(
            f"rule {rule.id!r}: <{rule.element} xml:id={xml_id!r}> has no "
            f"@{rule.subject.attribute} to build its subject IRI"
        )
    return URIRef(_resolve(value.strip(), mapping, rule, xml_id))


def _value(prop: PropertyRule, element, rule: MappingRule, xml_id: str,
           mapping: SemanticMapping) -> Node | None:
    if prop.source == "text":
        raw = " ".join(documentary_text(element).split())  # normalize-space(), as written
    elif prop.source == "regularised":
        raw = " ".join((regularised_form(element) or "").split())
        if not raw:
            if prop.fallback != "text":
                return None  # no regularised form -> no triple
            raw = " ".join(documentary_text(element).split())
    elif prop.source == "constant":
        raw = prop.value
    else:
        raw = element.get(prop.attribute)
        if raw is None:
            return None
    if prop.term == "iri":
        return URIRef(_resolve(raw.strip(), mapping, rule, xml_id))
    if prop.datatype is not None:
        return Literal(raw, datatype=URIRef(mapping.expand(prop.datatype)))
    return Literal(raw)


def _resolve(value: str, mapping: SemanticMapping, rule: MappingRule, xml_id: str) -> str:
    try:
        return mapping.resolve_iri(value)
    except MappingError as exc:
        raise MappingExecutionError(f"rule {rule.id!r}, TEI node {xml_id!r}: {exc}") from exc
