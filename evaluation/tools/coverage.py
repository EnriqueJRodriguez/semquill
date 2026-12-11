"""Reference-guided evaluation of charters D77 and D93 (criteria: ../criteria.md).

    python evaluation/tools/coverage.py          # compute and write the outputs
    python evaluation/tools/coverage.py --check  # compute and compare, write nothing

Inputs written by the researcher: ``<case>/inventory.json`` (knowledge units, scopes,
classification of every reference triple), ``<case>/representation.json`` (expected RDF
statements of each unit, annotations added to the base project, identifier
correspondences). Other inputs: the transcriptions and reference
graphs in ``reference-materials/``, the initial annotated projects
``<case>/initial-project/`` and the MCKG configuration in ``configurations/mckg/``.

The base project is the initial project with the shared MCKG profile, mapping and shapes
and the kinship stated explicitly (``tools/build_examples.py``, ``charter_project``); the
evaluated project is the base project with the additions and changes of
``representation.json``. Both charters use the same profile and mapping. The pipeline runs
through the application core: TEI, Relax NG and internal references, annotation
conservation, RDF with provenance records, SHACL.

Outputs (computed): ``<case>/project/`` (the evaluated project; ``tools/build_examples.py``
copies it to ``examples/<case>/project``), ``<case>/base-project/``,
``<case>/generated/<CASE>.tei.xml``, ``<case>/generated/<CASE>.ttl``, ``<case>/results.json``,
``<case>/inspection.md`` (checklist per unit: passage, annotations, values, TEI, RDF,
reference) and ``report.md``.

A target unit is represented when:
- RDF: every expected statement is in the generated graph and has a provenance record whose
  annotation overlaps the unit's evidence passage;
- TEI: those annotations are elements of the TEI (by xml:id), the TEI is valid, its internal
  references resolve and it conserves the annotations;
- annotated: those annotations exist in the project.
Generated triples outside the expected statements of all units are reported.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "src"))

from rdflib import Graph, URIRef  # noqa: E402
from rdflib.compare import isomorphic  # noqa: E402

from semquill.domain.annotation import Annotation, Target  # noqa: E402
from semquill.mapping.serialization import load_mapping  # noqa: E402
from semquill.profiles.loader import load_profile, profile_to_dict  # noqa: E402
from semquill.project.persistence import open_project, save_project  # noqa: E402
from semquill.project.project import Project  # noqa: E402
from semquill.project.workflow import check_integrity, classify, tei_conservation  # noqa: E402
from semquill.provenance.trace import traceability  # noqa: E402
from semquill.rdf.export import to_turtle  # noqa: E402
from semquill.validation.shacl import validate_shacl  # noqa: E402
from semquill.validation.shapes import ShapesGraph  # noqa: E402

_spec = importlib.util.spec_from_file_location("build_examples", ROOT / "tools" / "build_examples.py")
build_examples = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build_examples)
MCKG = HERE / "reference-materials"
CASES = (("d77", "D77"), ("d93", "D93"))
PREFIXES = {"ex": "http://example.org/", "crm": "http://www.cidoc-crm.org/cidoc-crm/",
            "xsd": "http://www.w3.org/2001/XMLSchema#",
            "wdt": "http://medievalcharterskg.wikibase.cloud/prop/direct/"}
TURTLE_PREFIXES = "".join(f"@prefix {p}: <{iri}> .\n" for p, iri in PREFIXES.items())
STRICT_SHAPES = ROOT / "configurations" / "mckg" / "shapes" / "mckg-source.strict.shacl.ttl"
LEVELS = ("annotated", "tei", "rdf")


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def triple(text: str):
    g = Graph().parse(data=f"{TURTLE_PREFIXES}{text} .", format="turtle")
    if len(g) != 1:
        raise SystemExit(f"not one triple: {text}")
    return next(iter(g))


def curie(graph: Graph, term) -> str:
    return term.n3(graph.namespace_manager)


def show(graph: Graph, t) -> str:
    return " ".join(curie(graph, x) for x in t).replace(
        "<http://www.w3.org/1999/02/22-rdf-syntax-ns#type>", "a")


def evaluated_project(case: str, representation: dict) -> tuple[Project, Project]:
    """The base project (the initial annotated project with the canonical MCKG profile,
    mapping, shapes and the explicit kinship, ``build_examples.charter_project``) and the
    evaluated one (base + additions/changes)."""
    base = build_examples.charter_project(case)
    block = base.source.blocks[0]
    if len(base.source.blocks) != 1:
        raise SystemExit(f"{case}: the charter is expected to be one block")
    changes = {c["id"]: c for c in representation["changes"]}
    annotations = [Annotation(a.id, a.target, a.type,
                              changes.get(a.id, {}).get("properties", a.properties),
                              regularised=changes.get(a.id, {}).get("regularised", a.regularised))
                   for a in base.annotations]
    missing = set(changes) - {a.id for a in base.annotations}
    if missing:
        raise SystemExit(f"{case}: changes name unknown annotations {sorted(missing)}")
    for add in representation["additions"]:
        if block.text.count(add["context"]) != 1:
            raise SystemExit(f"{add['id']}: context must occur exactly once")
        start = block.text.index(add["context"]) + add["context"].index(add["passage"])
        annotations.append(Annotation(add["id"], Target(block.id, start, start + len(add["passage"])),
                                      add["type"], add["properties"],
                                      regularised=add.get("regularised")))
    project = Project(base.source, base.profile, annotations, base.mapping, base.shapes,
                      base.records, base.labels)
    return base, project


def occurrences(text: str, passage: str) -> list[tuple[int, int]]:
    out, i = [], text.find(passage)
    while i >= 0:
        out.append((i, i + len(passage)))
        i = text.find(passage, i + 1)
    return out


def check_partition(inventory: dict, reference: Graph) -> list[str]:
    seen: dict = {}
    problems = []
    for unit in inventory["units"]:
        for text, category in unit["reference"]:
            t = triple(text)
            if t not in reference:
                problems.append(f"{unit['id']}: not a reference triple: {text}")
            if t in seen:
                problems.append(f"{unit['id']}: reference triple also in {seen[t]}: {text}")
            seen[t] = unit["id"]
    problems += [f"reference triple not classified: {show(reference, t)}"
                 for t in reference if t not in seen]
    return problems


def evaluate(case: str, name: str) -> tuple[dict, dict[Path, bytes]]:
    folder = HERE / case
    inventory = load(folder / "inventory.json")
    representation = load(folder / "representation.json")
    source_text = (MCKG / f"{name}.txt").read_text(encoding="utf-8")
    reference = Graph().parse(MCKG / f"{name}.ttl")
    problems = check_partition(inventory, reference)
    in_scope = [u for u in inventory["units"] if u["scope"] == "in"]
    # The evaluation target (researcher decision, 2026-12-08): the in-scope units that the
    # reference graph states, i.e. what the original says and the text supports. Other
    # in-scope units are described only when the configuration also states them (e.g. the
    # written form beside a regularised label), so that no generated triple is unexplained.
    target_ids = {u["id"] for u in in_scope if u["reference"]}
    described = set(representation["units"])
    if not target_ids <= described or not described <= {u["id"] for u in in_scope}:
        problems.append("representation.json must describe every target unit, and only "
                        "in-scope units")
    for unit in inventory["units"]:
        if unit["evidence"] not in source_text:
            problems.append(f"{unit['id']}: evidence not in the transcription")
    if problems:
        raise SystemExit(f"{name}: " + "; ".join(problems))

    base, project = evaluated_project(case, representation)
    text = project.source.blocks[0].text
    document = project.generate_tei()
    tei_report = project.validate_tei()
    conservation = tei_conservation(project, document)
    integrity = check_integrity(project.annotations, project.source, classify(project.profile),
                                project.records)
    project.generate_rdf()
    graph, provenance = project.rdf, project.provenance
    for prefix, iri in PREFIXES.items():
        graph.bind(prefix, iri)
    shacl = project.validate_shacl()
    strict = validate_shacl(graph, ShapesGraph.from_bytes(STRICT_SHAPES.read_bytes(), STRICT_SHAPES.name))
    tei_ok = tei_report.conforms and conservation.conserved
    by_id = {a.id: a for a in project.annotations}

    units, expected_all = [], set()
    for unit in in_scope:
        if unit["id"] not in described:
            continue
        rep = representation["units"][unit["id"]]
        row = {"id": unit["id"], "kind": unit["kind"], "statement": unit["statement"],
               "target": unit["id"] in target_ids}
        if "limitation" in rep:
            row.update({level: False for level in LEVELS}, status="not represented",
                       limitation=rep["limitation"])
            units.append(row)
            continue
        spans = occurrences(text, unit["evidence"])
        carriers, traced, present = set(), True, True
        for t in map(triple, rep["expected"]):
            expected_all.add(t)
            if t not in graph:
                present = False
                continue
            on_evidence = {d.annotation_id for d in provenance.for_triple(t)
                           if d.annotation_id in by_id
                           and any(by_id[d.annotation_id].target.start < e
                                   and s < by_id[d.annotation_id].target.end for s, e in spans)}
            traced &= bool(on_evidence)
            carriers |= on_evidence
        annotated = bool(carriers) and all(c in by_id for c in carriers)
        in_tei = annotated and tei_ok and all(document.node_for_annotation(c) is not None
                                              for c in carriers)
        rdf = present and traced
        row.update(annotated=annotated, tei=in_tei, rdf=rdf, annotations=sorted(carriers),
                   status="represented" if annotated and in_tei and rdf else "incomplete")
        units.append(row)
    outside = sorted(show(graph, t) for t in graph if t not in expected_all)
    guide = inspection(name, inventory, representation, units, project, document, graph,
                       reference)
    beyond = [u for u in units if not u["target"]]
    units = [u for u in units if u["target"]]
    target_expected = {t for u in in_scope if u["id"] in target_ids
                       for t in map(triple, representation["units"][u["id"]].get("expected", []))}
    beyond_triples = sorted(show(graph, t) for t in graph
                            if t in expected_all and t not in target_expected)

    def count(predicate) -> int:
        return sum(1 for u in units if predicate(u))

    by_kind: dict = {}
    for u in units:
        k = by_kind.setdefault(u["kind"], {"units": 0, "represented": 0})
        k["units"] += 1
        k["represented"] += u["status"] == "represented"
    categories: dict = {}
    for unit in inventory["units"]:
        for _, category in unit["reference"]:
            categories[category] = categories.get(category, 0) + 1

    alias = {URIRef(PREFIXES["ex"] + g.split(":")[1]): URIRef(PREFIXES["ex"] + r.split(":")[1])
             for g, r in representation.get("aligned", {}).items()}
    aligned_graph = Graph()
    for s, p, o in graph:
        aligned_graph.add((alias.get(s, s), p, alias.get(o, o)))

    # reference triples of the target units (stated by the text): generated, after the
    # checked IRI correspondences of criteria.md
    target_reference = [(text_, category) for u in in_scope if u["id"] in target_ids
                        for text_, category in u["reference"]]
    reference_missing = sorted(t for t, _ in target_reference if triple(t) not in aligned_graph)
    base.generate_tei()
    base_graph = base.generate_rdf().graph
    trace = traceability(graph, provenance)
    scope_counts: dict = {}
    for unit in inventory["units"]:
        scope_counts[unit["scope"]] = scope_counts.get(unit["scope"], 0) + 1
    files = {}
    for key, saved in (("project", project), ("base-project", base)):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "project"
            save_project(saved, target)
            for p in sorted(target.rglob("*")):
                if p.is_file():
                    files[folder / key / p.relative_to(target)] = p.read_bytes()
    results = {
        "case": name,
        "inventory": {"units": len(inventory["units"]), "scope": scope_counts,
                      "reference_triples": len(reference), "reference_categories": categories},
        "coverage": {
            "target": len(units),
            "in_scope": len(in_scope),
            "annotated": count(lambda u: u["annotated"]),
            "tei": count(lambda u: u["tei"]),
            "rdf": count(lambda u: u["rdf"]),
            "represented": count(lambda u: u["status"] == "represented"),
            "not_represented": count(lambda u: u["status"] != "represented"),
            "by_kind": by_kind,
            "triples_outside_expected": outside,
            "reference_triples_of_target": len(target_reference),
            "reference_triples_generated": len(target_reference) - len(reference_missing),
            "reference_triples_missing": reference_missing,
            "identifier_correspondences": representation.get("aligned", {}),
            "beyond_reference": {"units": len(beyond),
                                 "represented": sum(u["status"] == "represented" for u in beyond),
                                 "triples": beyond_triples},
        },
        "project": {
            "annotations": len(project.annotations),
            "added": len(representation["additions"]),
            "changed": len(representation["changes"]),
            "integrity_issues": [str(i) for i in integrity],
            "base_graph_contained": all(t in graph for t in base_graph),
            # statements of the base project the evaluated one no longer makes (and why:
            # the unit that now expects another form), never hidden
            "base_triples_not_generated": sorted(show(graph, t) for t in base_graph
                                                  if t not in graph),
            "configuration": {
                "profile": f"{project.profile.id} v{project.profile.version}",
                "profile_is_canonical": _same_profile(project.profile),
                "mapping_is_canonical": project.mapping == load_mapping(ROOT / "configurations" / "mckg" / "mapping.json"),
                "profile_sha256": _sha(files[folder / "project" / "profile" / "profile.json"]),
                "mapping_sha256": _sha(files[folder / "project" / "mappings" / "mapping.json"]),
            },
        },
        "tei": {"relax_ng_and_pointers_conform": tei_report.conforms,
                "errors": [r.message for r in tei_report.results],
                "conserved": conservation.conserved, "conservation_counts": conservation.counts,
                "missing": list(conservation.missing), "unexpected": list(conservation.unexpected)},
        "rdf": {"triples": len(graph), "base_project_triples": len(base_graph),
                "triples_with_derivation": trace.traced, "complete": trace.complete},
        "shacl": {"project_shapes": _shacl(shacl, graph), "strict_source_shapes": _shacl(strict, graph)},
        "units": units,
    }
    files[folder / "inspection.md"] = guide.encode("utf-8")
    files[folder / "generated" / f"{name}.tei.xml"] = document.to_bytes()
    files[folder / "generated" / f"{name}.ttl"] = to_turtle(graph).encode("utf-8")
    files[folder / "results.json"] = (json.dumps(results, ensure_ascii=False, indent=1)
                                      + "\n").encode("utf-8")
    if not isomorphic(Graph().parse(data=to_turtle(graph), format="turtle"), graph):
        raise SystemExit(f"{name}: Turtle round trip is not isomorphic")
    return results, files


def _tei_fragment(document, annotation_id: str, limit: int = 260) -> str:
    from lxml import etree
    node = document.node_for_annotation(annotation_id)
    if node is None:
        return "(not in the TEI)"
    text = etree.tostring(node, encoding="unicode", with_tail=False).replace(
        ' xmlns="http://www.tei-c.org/ns/1.0"', "")
    return text if len(text) <= limit else text[:limit] + "…"


def inspection(name: str, inventory: dict, representation: dict, rows: list[dict], project,
               document, graph: Graph, reference: Graph) -> str:
    """A checklist per unit, generated from the evaluation data (nothing kept by hand)."""
    units = {u["id"]: u for u in inventory["units"]}
    by_id = {a.id: a for a in project.annotations}
    target = [r for r in rows if r["target"]]
    beyond = [r for r in rows if not r["target"]]
    out = [f"# {name}: inspection checklist", "",
           "Generated by `evaluation/tools/coverage.py` from the inventory, "
           "`representation.json` and the evaluated project; do not edit. Open the project "
           f"`examples/{name.lower()}/project` in SemQuill (*File → Open project…*) and check "
           "each unit: the passage in the text, the annotation (its id is the TEI `xml:id`), the "
           "values, the TEI after *Export → TEI XML*, and the triples after *Export → RDF* "
           "(*RDF triples* shows the origin of each triple).", "",
           f"Target units (stated by the reference graph and the text): {len(target)}, "
           f"represented: {sum(r['status'] == 'represented' for r in target)}. Other units the "
           f"configuration also states: {len(beyond)}.", ""]

    def section(title, chosen):
        out.extend([f"## {title}", ""])
        for r in chosen:
            unit = units[r["id"]]
            mark = "x" if r["status"] == "represented" else " "
            out.append(f"### [{mark}] {r['id']} — {unit['statement']}")
            out.append("")
            out.append(f"- **Kind / model:** {unit['kind']} — {unit['model']}")
            out.append(f"- **Passage:** «{unit['evidence']}»")
            for a_id in r.get("annotations", []):
                a = by_id[a_id]
                extra = []
                if a.regularised is not None:
                    extra.append(f"regularised «{a.regularised}»")
                for k, v in a.properties.items():
                    if k not in ("type",):
                        extra.append(f"@{k}=`{v}`")
                out.append(f"- **Annotation** `{a_id}` ({a.type}): written "
                           f"«{a.annotated_text(project.source)}»"
                           + (f"; {'; '.join(extra)}" if extra else ""))
                out.append(f"  - TEI: `{_tei_fragment(document, a_id)}`")
            for t in representation["units"][r["id"]].get("expected", []):
                ok = "generated" if triple(t) in graph else "NOT generated"
                out.append(f"- **RDF** ({ok}): `{t}`")
            for t, category in unit["reference"]:
                ok = "in the generated graph" if triple(t) in graph else \
                    "not literally in the generated graph"
                out.append(f"- **Reference** ({category}; {ok}): `{t}`")
            out.append("")

    section("Units stated by the reference graph", target)
    if beyond:
        section("Other units the configuration states (the written form beside the regularised "
                "one)", beyond)
    return "\n".join(out) + "\n"


def _same_profile(profile) -> bool:
    """The project's profile states exactly what the canonical profile file states."""
    canonical = load_profile(ROOT / "configurations" / "mckg" / "profile.json")
    return profile_to_dict(profile, "tei_semantic.rng", explicit=True) == profile_to_dict(
        canonical, "tei_semantic.rng", explicit=True)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _shacl(report, graph: Graph) -> dict:
    return {"conforms": report.conforms,
            "results": sorted({(curie(graph, r.focus_node) if r.focus_node is not None else "",
                                curie(graph, r.result_path) if r.result_path is not None else "",
                                str(r.constraint).rsplit("#", 1)[-1]) for r in report.results})}


def pct(n: int, d: int) -> str:
    return f"{100 * n / d:.1f} %" if d else "—"


def report(results: list[dict]) -> str:
    lines = ["# Reference-guided evaluation of D77 and D93: results", "",
             "Generated by `evaluation/tools/coverage.py`; do not edit. "
             "Criteria: [criteria.md](criteria.md).", "",
             "## Inventory", "",
             "| | " + " | ".join(r["case"] for r in results) + " |", "|---|" + "---|" * len(results)]
    scopes = ("in", "outside-model", "external", "editorial", "uncertain", "withdrawn")
    lines.append("| Units identified | " + " | ".join(str(r["inventory"]["units"]) for r in results) + " |")
    for scope in scopes:
        lines.append(f"| … scope `{scope}` | "
                     + " | ".join(str(r["inventory"]["scope"].get(scope, 0)) for r in results) + " |")
    lines.append("| Reference triples, all classified | "
                 + " | ".join(str(r["inventory"]["reference_triples"]) for r in results) + " |")
    cats = ("explicit", "normalisation", "auxiliary", "identification", "external", "editorial", "uncertain")
    for c in cats:
        lines.append(f"| … `{c}` | " + " | ".join(
            str(r["inventory"]["reference_categories"].get(c, 0)) for r in results) + " |")
    lines += ["", "## Coverage of the target: what the reference graphs state and the text supports", "",
              "The target units are the in-scope units (stated by the text, within the MCKG model) "
              "that have at least one reference triple. Units the reference graphs do not state are "
              "not annotated for this evaluation.", "",
              "| Level | " + " | ".join(r["case"] for r in results) + " |", "|---|" + "---|" * len(results)]
    lines.append("| In-scope units of the inventory / target units | " + " | ".join(
        f"{r['coverage']['in_scope']} / {r['coverage']['target']}" for r in results) + " |")
    for key, label in (("annotated", "Annotated"), ("tei", "Serialised in TEI"),
                       ("rdf", "Generated as RDF and traced"), ("represented", "**Represented (all levels)**")):
        lines.append(f"| {label} | " + " | ".join(
            f"{r['coverage'][key]}/{r['coverage']['target']} ({pct(r['coverage'][key], r['coverage']['target'])})"
            for r in results) + " |")
    lines.append("| Reference triples of the target units generated (with the identifier correspondences) | "
                 + " | ".join(f"{r['coverage']['reference_triples_generated']}/"
                              f"{r['coverage']['reference_triples_of_target']}" for r in results) + " |")
    lines.append("| Other in-scope units also stated by the configuration (all represented) | "
                 + " | ".join(f"{r['coverage']['beyond_reference']['represented']}/"
                              f"{r['coverage']['beyond_reference']['units']}" for r in results) + " |")
    lines.append("| Generated triples outside the expected representations | " + " | ".join(
        str(len(r["coverage"]["triples_outside_expected"])) for r in results) + " |")
    lines += ["", "**By kind of unit** (represented / target)", "",
              "| Kind | " + " | ".join(r["case"] for r in results) + " |", "|---|" + "---|" * len(results)]
    kinds = sorted({k for r in results for k in r["coverage"]["by_kind"]})
    for k in kinds:
        lines.append(f"| {k} | " + " | ".join(
            "{represented}/{units}".format(**r["coverage"]["by_kind"].get(k, {"represented": 0, "units": 0}))
            for r in results) + " |")
    lines += ["", "## Verification of the evaluated projects", "",
              "| Check | " + " | ".join(r["case"] for r in results) + " |", "|---|" + "---|" * len(results)]
    rows = (
        ("Annotations (added / completed)", lambda r: f"{r['project']['annotations']} "
         f"(+{r['project']['added']} / {r['project']['changed']})"),
        ("Annotation model issues", lambda r: str(len(r["project"]["integrity_issues"]))),
        ("Relax NG and pointers", lambda r: "conform" if r["tei"]["relax_ng_and_pointers_conform"] else "errors"),
        ("Conservation TEI ↔ annotations", lambda r: "conserved" if r["tei"]["conserved"] else "not conserved"),
        ("Generated triples (base project)", lambda r: f"{r['rdf']['triples']} ({r['rdf']['base_project_triples']})"),
        ("Base project graph contained", lambda r: "yes" if r["project"]["base_graph_contained"] else "no"),
        ("Triples with provenance records", lambda r: f"{r['rdf']['triples_with_derivation']}/{r['rdf']['triples']}"),
        ("SHACL, project shapes (strict + extension)", lambda r: _verdict(r["shacl"]["project_shapes"])),
        ("SHACL, strict MCKG source-RDF shapes", lambda r: _verdict(r["shacl"]["strict_source_shapes"])),
        ("Profile = canonical `configurations/mckg/profile.json`", lambda r: "yes" if
         r["project"]["configuration"]["profile_is_canonical"] else "no"),
        ("Mapping = canonical `configurations/mckg/mapping.json`", lambda r: "yes" if
         r["project"]["configuration"]["mapping_is_canonical"] else "no"),
    )
    for label, fn in rows:
        lines.append(f"| {label} | " + " | ".join(fn(r) for r in results) + " |")
    same = len({(r["project"]["configuration"]["profile_sha256"], r["project"]["configuration"]["mapping_sha256"])
                for r in results}) == 1
    lines += ["", f"Both cases use {'the same' if same else 'different'} profile and mapping files.", ""]
    for r in results:
        extra = r["coverage"]["beyond_reference"]["triples"]
        if extra:
            lines += [f"Statements of the evaluated {r['case']} project that the reference graph does "
                      "not make, each a unit of the inventory (the form as written beside the "
                      "regularised one):", ""] + [f"- `{t}`" for t in extra] + [""]
        missing = r["coverage"]["reference_triples_missing"]
        if missing:
            lines += [f"Reference triples of the {r['case']} target units not generated:", ""] + [
                f"- `{t}`" for t in missing] + [""]
    for r in results:
        gone = r["project"]["base_triples_not_generated"]
        if gone:
            lines += [f"Statements of the base project that the evaluated {r['case']} project no "
                      "longer generates:", ""] + [f"- `{t}`" for t in gone] + [""]
    for r in results:
        res = r["shacl"]["project_shapes"]["results"]
        if res:
            lines += [f"SHACL results for {r['case']} (focus node, path, constraint):", ""]
            lines += [f"- `{f}` `{p}` {c}" for f, p, c in res] + [""]
    lines += ["## Target units not represented", ""]
    for r in results:
        left = [u for u in r["units"] if u["status"] != "represented"]
        lines += [f"**{r['case']}**: " + ("none." if not left else ""), ""]
        if left:
            lines += ["| Unit | Statement | Limitation |", "|---|---|---|"]
            lines += [f"| {u['id']} | {u['statement']} | {u.get('limitation', u['status'])} |"
                      for u in left] + [""]
    return "\n".join(lines)


def _verdict(s: dict) -> str:
    return "conforms" if s["conforms"] else f"{len(s['results'])} result(s)"


def main(argv: list[str]) -> int:
    check = "--check" in argv
    outputs: dict[Path, bytes] = {}
    results = []
    for case, name in CASES:
        res, files = evaluate(case, name)
        results.append(res)
        outputs.update(files)
    outputs[HERE / "report.md"] = (report(results) + "\n").encode("utf-8")
    stale = []
    for path, data in outputs.items():
        if check:
            if not path.is_file() or path.read_bytes() != data:
                stale.append(path.relative_to(ROOT).as_posix())
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    for r in results:
        c = r["coverage"]
        print(f"{r['case']}: represented {c['represented']}/{c['target']}, "
              f"outside expected {len(c['triples_outside_expected'])}, "
              f"SHACL {_verdict(r['shacl']['project_shapes'])}")
    if stale:
        print("out of date (run without --check):", *stale, sep="\n  ")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
