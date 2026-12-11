"""Mapping coverage: what the mapping did with each annotation.

For every annotation element of the TEI document:

* the mapping rules that select it (element + exact condition, as the executor);
* the triples and resources derived from it (from provenance);
* its status: ``transformed`` (at least one triple), ``selected-without-output``
  (a rule selects it but nothing was derived, e.g. an empty attribute) or
  ``no-rule``;
* pointers that cannot be resolved (missing targets).

An annotation without a rule is kept in the project and in the TEI; it just
produces no RDF. The report reads the generated artefacts and changes nothing.
Entity register entries (entities without mention) are reported like
annotations, with ``register=True``. Counts are per TEI node; a triple derived
by a rule from several nodes is counted for each of them.
"""

from __future__ import annotations

from dataclasses import dataclass

from semquill.domain.mapping import SemanticMapping
from semquill.rdf.executor import MappingResult
from semquill.tei.document import XML_ID, TEIDocument, tei

TRANSFORMED, NO_OUTPUT, NO_RULE = "transformed", "selected-without-output", "no-rule"


@dataclass(frozen=True)
class AnnotationCoverage:
    annotation_id: str
    element: str
    rules: tuple[str, ...]
    triples: int
    resources: int
    status: str
    unresolved: tuple[str, ...] = ()  # pointers naming no element of the document
    register: bool = False  # an entity register entry, not an annotation on a passage


@dataclass(frozen=True)
class CoverageReport:
    items: tuple[AnnotationCoverage, ...]
    triples: int  # triples in the graph
    traced_triples: int  # triples with at least one provenance record
    error: str | None = None  # why RDF could not be generated, if it could not

    def with_status(self, status: str) -> tuple[AnnotationCoverage, ...]:
        return tuple(i for i in self.items if i.status == status)

    @property
    def unresolved(self) -> tuple[AnnotationCoverage, ...]:
        return tuple(i for i in self.items if i.unresolved)

    def summary(self) -> str:
        parts = [f"{len(self.with_status(TRANSFORMED))} annotation(s) transformed",
                 f"{len(self.with_status(NO_RULE))} without mapping rule",
                 f"{len(self.with_status(NO_OUTPUT))} selected without output",
                 f"{len(self.unresolved)} with unresolved references",
                 f"{self.triples} triple(s), {self.traced_triples} traced"]
        text = "; ".join(parts) + "."
        if self.error:
            text += f" RDF could not be generated: {self.error}"
        return text


def mapping_coverage(document: TEIDocument, mapping: SemanticMapping,
                     result: MappingResult | None = None,
                     error: str | None = None) -> CoverageReport:
    """Coverage of ``mapping`` over the annotation elements of ``document``."""
    text = document.root.find(tei("text"))
    ids = {el.get(XML_ID) for el in text.iter() if el.get(XML_ID)} if text is not None else set()
    triples_by: dict[str, int] = {}
    resources_by: dict[str, int] = {}
    traced = 0
    if result is not None:
        for record in result.provenance.triple_records():
            if record.tei_node_id:
                triples_by[record.tei_node_id] = triples_by.get(record.tei_node_id, 0) + 1
        for record in result.provenance.resource_records():
            if record.tei_node_id:
                resources_by[record.tei_node_id] = resources_by.get(record.tei_node_id, 0) + 1
        traced = sum(1 for t in result.graph if result.provenance.for_triple(t))
    items = []
    nodes = [(a, x, False) for a, x in document.annotation_to_xml_id.items()]
    nodes += [(r, x, True) for r, x in document.record_to_xml_id.items()]
    for annotation_id, xml_id, register in nodes:
        element = document.node(xml_id)
        if element is None:
            continue
        local = element.tag.split("}")[-1]
        rules = tuple(r.id for r in mapping.rules if r.element == local
                      and (r.match is None or r.match.matches(element)))
        unresolved = []
        for r in mapping.rules:
            if r.id not in rules:
                continue
            for p in r.properties:
                if p.source != "reference":
                    continue
                for token in (element.get(p.attribute) or "").split():
                    if not token.startswith("#") or token[1:] not in ids:
                        unresolved.append(token)
        triples = triples_by.get(xml_id, 0)
        status = TRANSFORMED if triples else (NO_OUTPUT if rules else NO_RULE)
        items.append(AnnotationCoverage(annotation_id, local, rules, triples,
                                        resources_by.get(xml_id, 0), status,
                                        tuple(dict.fromkeys(unresolved)), register))
    return CoverageReport(tuple(items), len(result.graph) if result is not None else 0,
                          traced, error)
