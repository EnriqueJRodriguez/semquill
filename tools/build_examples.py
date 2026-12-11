"""Build the self-contained examples from their sources (deterministic), or check them.

Every generated file under ``examples/`` is a controlled copy or a computed output:
nothing there is edited by hand except the READMEs, the synthetic texts and
``prosopography/reference/expected.ttl``. ``--check`` rebuilds in memory and compares
bytes, so the copies never diverge from their sources.

| File | Source |
|---|---|
| ``d93|d77/source/D9x.txt``, ``reference/D9x.ttl`` | ``evaluation/reference-materials/`` (third-party material) |
| ``*/profile/mckg-profile.zip`` | ``configurations/mckg/`` (``tools/build_profiles.py``) |
| ``*/mapping/mapping.json`` | ``configurations/mckg/mapping.json`` (shared MCKG mapping) |
| ``*/shapes/mckg-source.strict.shacl.ttl`` | ``configurations/mckg/shapes/mckg-source.strict.shacl.ttl`` (strict MCKG source-RDF shapes) |
| ``*/shapes/mckg-extended.shacl.ttl`` | the strict shapes followed by ``configurations/mckg/shapes/mckg-extension.shacl.ttl`` |
| ``d93|d77/project/``, ``expected/`` | the evaluated project of ``evaluation/<case>/project`` and its generated TEI and RDF; its base (``charter_project``) is the initial annotated project ``evaluation/<case>/initial-project`` with the MCKG profile applied (``Project.set_profile``: refused if any annotation would change meaning), the kinship listed in ``STATED_KINSHIP``, the shared mapping and the extended shapes |
| ``publications/profile/``, ``mapping/``, ``shapes/`` | ``configurations/publications/`` |
| ``publications/project/``, ``expected/`` | ``publications/source/publications.txt`` annotated as listed in ``PUBLICATIONS`` below |
| ``prosopography/profile/mckg-profile.zip`` | ``configurations/mckg/`` |
| ``prosopography/mapping/mapping.json`` | ``configurations/mckg/mapping.json`` (shared MCKG mapping) |
| ``prosopography/shapes/mckg-extended.shacl.ttl`` | the strict shapes followed by ``configurations/mckg/shapes/mckg-extension.shacl.ttl`` |
| ``prosopography/project/``, ``expected/`` | ``prosopography/source/synthetic-charter.txt`` annotated as listed in ``SYNTHETIC`` below (fixed ids) |

``prosopography/reference/expected.ttl`` and the source text are written by hand, not
generated; the tests compare the generated RDF with that file.

Usage: ``python tools/build_examples.py [--check]``
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from semquill.domain.annotation import Annotation, Target  # noqa: E402
from semquill.importers.txt import import_txt  # noqa: E402
from semquill.mapping.serialization import load_mapping  # noqa: E402
from semquill.profiles.package import read_package  # noqa: E402
from semquill.project.persistence import open_project, save_project  # noqa: E402
from semquill.project.project import Project  # noqa: E402
from semquill.rdf.export import to_turtle  # noqa: E402
from semquill.validation.shapes import ShapesGraph, load_shapes  # noqa: E402

MCKG = ROOT / "evaluation" / "reference-materials"
MCKG_CONFIG = ROOT / "configurations" / "mckg"
PUB_CONFIG = ROOT / "configurations" / "publications"
EXAMPLES = ROOT / "examples"
SHAPES = "mckg-source.strict.shacl.ttl"
EXTENDED_SHAPES = "mckg-extended.shacl.ttl"
SYNTHETIC_SOURCE = EXAMPLES / "prosopography" / "source" / "synthetic-charter.txt"
COVERAGE = ROOT / "evaluation"
PUB = EXAMPLES / "publications"

# The synthetic prosopography example: (id, type, text, properties, children).
# Top-level passages are the first occurrence of their text in the block; children are
# searched inside their parent's passage. Relations point to annotations ("#" + id).
SYNTHETIC = {
    "b2": [
        ("syn-01", "holds-office", "el rey don Fernando el quarto",
         {"ref": "#SynP1", "corresp": "#syn-03"}, [
             ("syn-02", "person", "don Fernando el quarto", {"ref": "#SynP1"}),
             ("syn-03", "office", "rey", {"ref": "#SynOf2"}),
             ("syn-04", "title", "don", {"ref": "#SynP1"}),
             ("syn-05", "given-name", "Fernando", {"ref": "#SynP1"}),
             ("syn-06", "regnal-ordinal", "quarto", {"ref": "#SynP1"})]),
        ("syn-07", "has-occupation", "Martín Pérez, dicho el Royo, ferrero",
         {"ref": "#SynP2", "corresp": "#syn-12"}, [
             ("syn-08", "person", "Martín Pérez", {"ref": "#SynP2"}),
             ("syn-09", "given-name", "Martín", {"ref": "#SynP2"}),
             ("syn-10", "family-name", "Pérez", {"ref": "#SynP2"}),
             ("syn-11", "nickname", "el Royo", {"ref": "#SynP2"}),
             ("syn-12", "occupation", "ferrero", {"ref": "#SynOc1"})]),
        ("syn-13", "works-in", "en Toro", {"ref": "#SynP2", "corresp": "#syn-14"}, [
            ("syn-14", "place", "Toro", {"ref": "#Toro"})]),
        ("syn-15", "residence", "morador en Villanueva",
         {"ref": "#SynP2", "corresp": "#syn-16"}, [
             ("syn-16", "place", "Villanueva", {"ref": "#Villanueva"})]),
        ("syn-17", "mother", "fijo de Pero Martínez e de María Gómez",
         {"ref": "#SynP2", "corresp": "#syn-22"}, [
             ("syn-18", "father", "fijo de Pero Martínez",
              {"ref": "#SynP2", "corresp": "#syn-19"}),
             ("syn-19", "person", "Pero Martínez", {"ref": "#SynP3"}),
             ("syn-20", "given-name", "Pero", {"ref": "#SynP3"}),
             ("syn-21", "family-name", "Martínez", {"ref": "#SynP3"}),
             ("syn-22", "person", "María Gómez", {"ref": "#SynP4"}),
             ("syn-23", "given-name", "María", {"ref": "#SynP4"}),
             ("syn-24", "family-name", "Gómez", {"ref": "#SynP4"})]),
        ("syn-25", "person", "Sancha Pérez", {"ref": "#SynP5"}, [
            ("syn-26", "given-name", "Sancha", {"ref": "#SynP5"}),
            ("syn-27", "family-name", "Pérez", {"ref": "#SynP5"})]),
        ("syn-28", "sibling", "su hermana", {"ref": "#SynP2", "corresp": "#syn-25"}, []),
        ("syn-29", "person", "Elvira Fernández", {"ref": "#SynP6"}, [
            ("syn-30", "given-name", "Elvira", {"ref": "#SynP6"}),
            ("syn-31", "family-name", "Fernández", {"ref": "#SynP6"})]),
        ("syn-32", "spouse", "muger del dicho Martín Pérez",
         {"ref": "#SynP6", "corresp": "#syn-33"}, [
             ("syn-33", "person", "Martín Pérez", {"ref": "#SynP2"})]),
        ("syn-34", "person", "Gonçalo Pérez", {"ref": "#SynP7"}, [
            ("syn-35", "given-name", "Gonçalo", {"ref": "#SynP7"}),
            ("syn-36", "family-name", "Pérez", {"ref": "#SynP7"})]),
        ("syn-37", "relative", "nuestro sobrino", {"ref": "#SynP2", "corresp": "#syn-34"}, []),
        ("syn-38", "child", "es fijo de Sancha Pérez", {"ref": "#SynP5", "corresp": "#syn-34"}, [
            ("syn-39", "person", "Sancha Pérez", {"ref": "#SynP5"})]),
    ],
    "b3": [
        ("syn-40", "holds-office", "Johan Alfonso, alcalde del rey en Toro",
         {"ref": "#SynP8", "corresp": "#syn-44"}, [
             ("syn-41", "person", "Johan Alfonso", {"ref": "#SynP8"}),
             ("syn-42", "given-name", "Johan", {"ref": "#SynP8"}),
             ("syn-43", "family-name", "Alfonso", {"ref": "#SynP8"}),
             ("syn-44", "office", "alcalde del rey en Toro", {"ref": "#SynOf1"}),
             ("syn-45", "jurisdiction", "en Toro", {"ref": "#SynOf1", "corresp": "#syn-46"}),
             ("syn-46", "place", "Toro", {"ref": "#Toro"})]),
        ("syn-47", "has-occupation", "Diego Martínez, escrivano",
         {"ref": "#SynP9", "corresp": "#syn-51"}, [
             ("syn-48", "person", "Diego Martínez", {"ref": "#SynP9"}),
             ("syn-49", "given-name", "Diego", {"ref": "#SynP9"}),
             ("syn-50", "family-name", "Martínez", {"ref": "#SynP9"}),
             ("syn-51", "occupation", "escrivano", {"ref": "#SynOc2"})]),
    ],
}

# The synthetic publications example, annotated completely (same structure as SYNTHETIC).
PUBLICATIONS = {
    "b1": [
        ("pub-01", "researcher", "Ada Fernández", {"ref": "#researcher-1"}, []),
        ("pub-02", "affiliated-with", "researcher at the University of Valladolid",
         {"ref": "#researcher-1", "corresp": "#pub-03"}, [
             ("pub-03", "institution", "University of Valladolid", {"ref": "#institution-1"})]),
        ("pub-04", "author-of", "is the author of the article Linked charters (2021)",
         {"ref": "#researcher-1", "corresp": "#pub-05"}, [
             ("pub-05", "publication", "article Linked charters (2021)",
              {"ref": "#publication-1"}),
             ("pub-06", "title", "Linked charters", {"ref": "#publication-1"}),
             ("pub-07", "year", "2021", {"ref": "#publication-1"})]),
    ],
    "b2": [
        ("pub-08", "author-of", "Her second article", {"ref": "#researcher-1",
                                                        "corresp": "#pub-09"}, []),
        ("pub-09", "publication", "Charters as data (2023)", {"ref": "#publication-2"}, [
            ("pub-10", "title", "Charters as data", {"ref": "#publication-2"}),
            ("pub-11", "year", "2023", {"ref": "#publication-2"})]),
        ("pub-12", "cites", "cites the article Linked charters (2021)",
         {"ref": "#publication-2", "corresp": "#pub-13"}, [
             ("pub-13", "publication", "Linked charters (2021)", {"ref": "#publication-1"})]),
        ("pub-14", "date-expression", "12 May 2023", {"when": "2023-05-12"}, []),
    ],
}

# Kinship stated explicitly in the ready D77/D93 projects, on the evidence passage of
# the relation it complements: (id, type, passage of, subject @ref, object annotation).
# The per-charter mapping of the initial projects derived these triples (inverse
# father/mother → child, symmetric spouse); the shared MCKG mapping derives nothing, so
# they are annotated instead and the base projects give the same RDF as the initial
# projects with their own mapping (a test checks the isomorphism).
STATED_KINSHIP = {
    "d77": [
        ("ann-d77-r23", "child", "ann-d77-r17", "#D77P538", "#ann-d77-001"),
        ("ann-d77-r24", "child", "ann-d77-r18", "#D77P223", "#ann-d77-001"),
        ("ann-d77-r25", "child", "ann-d77-r19", "#D77P595", "#ann-d77-045"),
        ("ann-d77-r26", "spouse", "ann-d77-r16", "#D77P154", "#ann-d77-013"),
    ],
    "d93": [
        ("ann-d93-r22", "child", "ann-d93-r12", "#D93P268", "#ann-d93-001"),
        ("ann-d93-r23", "child", "ann-d93-r13", "#D93P142", "#ann-d93-001"),
        ("ann-d93-r24", "spouse", "ann-d93-r14", "#D93P268", "#ann-d93-007"),
        ("ann-d93-r25", "child", "ann-d93-r17", "#D93PB1", "#ann-d93-026"),
    ],
}


def synthetic_annotations(source, spec: dict | None = None) -> list[Annotation]:
    out = []
    for block_id, entries in (SYNTHETIC if spec is None else spec).items():
        text = source.block(block_id).text
        for id_, type_, passage, props, children in entries:
            start = text.index(passage)  # ValueError if the text changed
            end = start + len(passage)
            out.append(Annotation(id_, Target(block_id, start, end), type_, props))
            for cid, ctype, ctext, cprops in children:
                cs = text.index(ctext, start, end)
                out.append(Annotation(cid, Target(block_id, cs, cs + len(ctext)), ctype, cprops))
    return out


def extended_shapes() -> bytes:
    return ((MCKG_CONFIG / "shapes" / SHAPES).read_bytes() + b"\n"
            + (MCKG_CONFIG / "shapes" / "mckg-extension.shacl.ttl").read_bytes())


def synthetic_project() -> Project:
    source = import_txt(SYNTHETIC_SOURCE)
    return Project(source, read_package(MCKG_CONFIG / "mckg-profile.zip"),
                   synthetic_annotations(source),
                   load_mapping(MCKG_CONFIG / "mapping.json"),
                   ShapesGraph.from_bytes(extended_shapes(), EXTENDED_SHAPES))


def publications_project() -> Project:
    source = import_txt(PUB / "source" / "publications.txt")
    return Project(source, read_package(PUB_CONFIG / "publications-profile.zip"),
                   synthetic_annotations(source, PUBLICATIONS),
                   load_mapping(PUB_CONFIG / "mapping.json"),
                   load_shapes(PUB_CONFIG / "shapes.ttl"))


def expected_outputs(project: Project, name: str) -> dict[str, bytes]:
    """TEI and Turtle the project gives (what the interface shows after Export)."""
    tei = project.generate_tei()
    graph = project.generate_rdf().graph
    return {f"{name}.tei.xml": tei.to_bytes(), f"{name}.ttl": to_turtle(graph).encode("utf-8")}


def _saved_files(project: Project) -> dict[str, bytes]:
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "project"
        save_project(project, target)
        return {p.relative_to(target).as_posix(): p.read_bytes()
                for p in sorted(target.rglob("*")) if p.is_file()}


def charter_project(case: str) -> Project:
    """The initial annotated project of ``case`` (``evaluation/<case>/
    initial-project``) with the canonical MCKG profile, the kinship of ``STATED_KINSHIP``,
    the shared MCKG mapping and the extended shapes."""
    initial = open_project(COVERAGE / case / "initial-project")
    initial.set_profile(read_package(MCKG_CONFIG / "mckg-profile.zip"))
    passages = {a.id: a.target for a in initial.annotations}
    stated = [Annotation(id_, passages[evidence], type_, {"ref": ref, "corresp": obj})
              for id_, type_, evidence, ref, obj in STATED_KINSHIP[case]]
    return Project(initial.source, initial.profile, [*initial.annotations, *stated],
                   load_mapping(MCKG_CONFIG / "mapping.json"),
                   ShapesGraph.from_bytes(extended_shapes(), EXTENDED_SHAPES),
                   initial.records, initial.labels)


def outputs() -> dict[Path, bytes]:
    out: dict[Path, bytes] = {}
    for case, name in (("d93", "D93"), ("d77", "D77")):
        folder = EXAMPLES / case
        out[folder / "source" / f"{name}.txt"] = (MCKG / f"{name}.txt").read_bytes()
        out[folder / "reference" / f"{name}.ttl"] = (MCKG / f"{name}.ttl").read_bytes()
        out[folder / "profile" / "mckg-profile.zip"] = (
            MCKG_CONFIG / "mckg-profile.zip").read_bytes()
        out[folder / "mapping" / "mapping.json"] = (
            MCKG_CONFIG / "mapping.json").read_bytes()
        out[folder / "shapes" / SHAPES] = (MCKG_CONFIG / "shapes" / SHAPES).read_bytes()
        out[folder / "shapes" / EXTENDED_SHAPES] = extended_shapes()
        # The ready project is the evaluated project of the documentary coverage evaluation
        # (base of charter_project() + the annotations of representation.json), made by
        # evaluation/tools/coverage.py; its base is kept there as
        # base-project/.
        evaluated = COVERAGE / case
        for path in sorted((evaluated / "project").rglob("*")):
            if path.is_file():
                out[folder / "project" / path.relative_to(evaluated / "project")] = (
                    path.read_bytes())
        for rel in (f"generated/{name}.tei.xml", f"generated/{name}.ttl"):
            out[folder / "expected" / Path(rel).name] = (evaluated / rel).read_bytes()
    out[PUB / "profile" / "publications-profile.zip"] = (
        PUB_CONFIG / "publications-profile.zip").read_bytes()
    out[PUB / "mapping" / "mapping.json"] = (PUB_CONFIG / "mapping.json").read_bytes()
    out[PUB / "shapes" / "shapes.ttl"] = (PUB_CONFIG / "shapes.ttl").read_bytes()
    publications = publications_project()
    for rel, data in _saved_files(publications).items():
        out[PUB / "project" / rel] = data
    for rel, data in expected_outputs(publications, "publications").items():
        out[PUB / "expected" / rel] = data
    syn = EXAMPLES / "prosopography"
    out[syn / "profile" / "mckg-profile.zip"] = (
        MCKG_CONFIG / "mckg-profile.zip").read_bytes()
    out[syn / "mapping" / "mapping.json"] = (MCKG_CONFIG / "mapping.json").read_bytes()
    out[syn / "shapes" / EXTENDED_SHAPES] = extended_shapes()
    synthetic = synthetic_project()
    for rel, data in _saved_files(synthetic).items():
        out[syn / "project" / rel] = data
    for rel, data in expected_outputs(synthetic, "synthetic-charter").items():
        out[syn / "expected" / rel] = data
    return out


def main(argv: list[str]) -> int:
    check = "--check" in argv
    stale = []
    for path, data in outputs().items():
        if check:
            if not path.is_file() or path.read_bytes() != data:
                stale.append(path.relative_to(ROOT).as_posix())
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            print("wrote", path.relative_to(ROOT).as_posix())
    if stale:
        print("out of date (run without --check):", *stale, sep="\n  ")
        return 1
    if check:
        print("Examples are up to date with their canonical sources.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
