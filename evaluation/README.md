# Evaluation and reproducibility

This folder contains the reference-guided evaluation of SemQuill on two historical
charters with the reference graphs of the Medieval Charters Knowledge Graph (MCKG):
**D77** (a sale, 1343) and **D93** (a compensation, 1348). It contains every input,
configuration, project, script and result needed to reproduce the reported figures. Paths
are relative to the repository root.

## 1. Evaluation objective

The evaluation assesses the representational capabilities of SemQuill using two historical
charters and a shared annotation profile and declarative RDF mapping.

It examines whether reference-derived knowledge units supported by documentary evidence can
be represented through semantic annotation, valid TEI serialisation and RDF generation,
while ensuring annotation conservation, triple-level traceability and conformance to the
configured SHACL constraints.

## 2. Method

**Knowledge units.** Each charter was analysed into knowledge units within the MCKG model:
entities, properties, relations, written and regularised forms, event types,
participations, quantities and dates. Each unit has an evidence passage in the
transcription and a scope (inside the model and stated by the text, or outside the model,
external, editorial, uncertain, withdrawn). Every triple of the reference graph is assigned
to exactly one unit and given a category (explicit, normalisation, auxiliary,
identification, external, editorial, uncertain). The inventories were fixed before the
projects were annotated. Criteria, scopes, categories and the accepted equivalences are
defined in [`criteria.md`](criteria.md).

**Target.** The evaluation targets in-scope knowledge units represented by at least one
triple in the reference graph: 114 of 130 in-scope units for D77 and 91 of 123 for D93.
This scope was adopted after an initial measurement over all in-scope units to focus the
evaluation on knowledge represented in the existing MCKG graphs, rather than on exhaustive
representation of the documentary content. The complete inventories retain all identified
units, including those outside the evaluation target.

**Expected RDF statements.** For each unit, `representation.json` lists the RDF statements
that represent it. One identifier correspondence is accepted per charter: the IRI of the
time-span node of the dated event, which is a serialisation choice (same classes and
literal values, one to one).

**Projects.** Both charters are annotated with the same shared configuration: the MCKG
annotation profile, the shared MCKG mapping and the configured SHACL constraints, that is,
the strict shapes of the MCKG source RDF and the extended shapes of the projects (strict
shapes and extension shapes together), all in `configurations/mckg/`. The annotations use
the identifiers of the reference graphs.

**Measurement.** `evaluation/tools/coverage.py` runs the pipeline through the application core,
without the interface: TEI generation, Relax NG and reference validation, annotation
conservation, RDF generation with provenance records, and SHACL validation. A unit counts
as represented only when its annotations exist, are serialised in the valid TEI, and every
expected statement is generated and traced by a provenance record to an annotation that
overlaps the unit's evidence passage. Generated statements outside the expected
representations are reported.

**Reference graphs.** The reference graphs are the MCKG source RDF of the two charters
([`reference-materials/`](reference-materials/README.md)).

The inventories are one reader's analysis of the charters under the stated criteria; they
have not been reviewed by a second annotator or by the MCKG editors.

## 3. Results

| Measure | D77 | D93 | Total |
|---|---:|---:|---:|
| Target knowledge units represented (representational coverage) | 114/114 | 91/91 | 205/205 |
| Reference triples of the target units reproduced | 126/126 | 103/103 | 229/229 |
| Annotations | 112 | 89 | |
| Generated RDF triples | 133 | 108 | 241 |
| Triples with provenance records (triple-level traceability) | 133/133 | 108/108 | 241/241 |
| Generated triples outside the expected RDF statements | 0 | 0 | 0 |
| Annotation model integrity issues | 0 | 0 | 0 |
| TEI valid (Relax NG and internal references) | yes | yes | |
| Annotation conservation (annotations recovered from the TEI) | yes | yes | |
| SHACL, strict MCKG source-RDF shapes | conforms | conforms | |
| SHACL, extended shapes of the projects | conforms | conforms | |

**241 generated triples for 229 reference triples.** The twelve additional triples, seven
in D77 and five in D93, are the original written forms of places, occupations and public
offices (`crm:P1_is_identified_by`, e.g. *mercador* beside the regularised *Mercador*). The
mapping states both forms, because the MCKG model allows multiple appellations for those
classes; the reference graphs give only the regularised one. Each of them is an expected
statement of a knowledge unit of the inventory (the written form) and is listed in the
`results.json` of its charter (`beyond_reference`).

**Reuse of the configuration.** Both charters use the same profile and mapping files, and
the synthetic prosopography example (`examples/prosopography/`) uses them as well: 54
triples, isomorphic to its hand-written expected graph. The synthetic publications example
(`examples/publications/`) uses an independent profile and a schema.org mapping: 14 triples.

**Provenance-based diagnosis.** Two controlled errors are introduced in copies of each
evaluated project: a relation annotation without its link, and a wrong predicate in a
mapping rule (`tests/competency/test_charter_repair_scenarios.py`). In both cases:

1. SHACL validation detects the violation;
2. the provenance records of the focus node or of the affected triples are retrieved;
3. from them SemQuill identifies the annotation and passage, the mapping rule and, where
   the constraint allows it, the annotation field potentially related to the violation;
4. this information guides the researcher, who makes the correction (the tests apply it
   in the researcher's place); SemQuill does not repair annotations or mappings
   automatically;
5. TEI and RDF are regenerated and validated again, and the project conforms.

The general diagnosis workflow is covered by
`tests/competency/test_validation_driven_repair.py`,
`tests/integration/test_validation_diagnosis.py` and `tests/integration/test_documentary_origin.py`.

## 4. Material

### Inputs

| Input | Path | Origin |
|---|---|---|
| Transcriptions, reference graphs, MCKG ShEx schemas | `evaluation/reference-materials/` | Third-party material ([`../NOTICE.md`](../NOTICE.md)) |
| Criteria: scopes, categories, equivalences, levels | `evaluation/criteria.md` | Written by the researcher |
| Inventories of knowledge units: evidence passages, scopes, classification of every reference triple | `evaluation/d77/inventory.json`, `evaluation/d93/inventory.json` | Written by the researcher |
| Expected RDF statements per unit, identifier correspondences, annotations added to the base project | `evaluation/d77/representation.json`, `evaluation/d93/representation.json` | Written by the researcher |
| Initial annotated projects (annotations with the identifiers of the reference graphs, per-charter configuration) | `evaluation/d77/initial-project/`, `evaluation/d93/initial-project/` | Annotated by the researcher; fixed input |
| Shared configuration: profile, mapping, shapes | `configurations/mckg/` | Master sources |
| Kinship stated explicitly in the base projects | `STATED_KINSHIP` in `tools/build_examples.py` | Written by the researcher |
| Scripts | `tools/build_profiles.py`, `tools/build_examples.py`, `evaluation/tools/coverage.py` | |

The inventories, the expected statements and the classification of the reference triples
are the researcher's interpretation of the documents; the scripts check their consistency
(every reference triple belongs to exactly one unit; every evidence passage occurs in the
transcription) but do not produce them.

### Outputs

Every output is computed by the scripts from the inputs above.

| Output | Path | Computed by |
|---|---|---|
| Profile packages and schema copies | `configurations/*/*.zip`, `configurations/*/*.rng` | `tools/build_profiles.py` |
| Base projects: the initial annotations with the shared configuration and the explicitly stated kinship | `evaluation/d77/base-project/`, `evaluation/d93/base-project/` | `evaluation/tools/coverage.py` |
| Evaluated projects: the base project plus the annotations of `representation.json` | `evaluation/d77/project/`, `evaluation/d93/project/` | `evaluation/tools/coverage.py` |
| Generated TEI and RDF | `evaluation/d77/generated/`, `evaluation/d93/generated/` | `evaluation/tools/coverage.py` |
| Results per unit and per charter | `evaluation/d77/results.json`, `evaluation/d93/results.json`, `evaluation/report.md` | `evaluation/tools/coverage.py` |
| Inspection checklist per knowledge unit (passage, annotations, values, TEI, generated and reference triples) | `evaluation/d77/inspection.md`, `evaluation/d93/inspection.md` | `evaluation/tools/coverage.py` |
| Example projects and their expected TEI and RDF | `examples/` (except the READMEs, the synthetic texts and `examples/prosopography/reference/expected.ttl`) | `tools/build_examples.py` |

**Initial, base and evaluated projects.** The *initial project* of each charter holds the
annotations made first, with the identifiers of the reference graph and a per-charter
configuration. The *base project* applies the shared profile, mapping and shapes to the
same annotations; four kinship relations per charter, which the per-charter mapping
derived and the shared mapping does not derive, are stated as annotations on the same
evidence passages. The *evaluated project* is the base project plus the annotations listed
in `representation.json` (additions and completed values). `coverage.py` builds the base
project from the initial project and the evaluated project from the base project, so every
change to the annotations and configuration can be inspected.

## 5. Reproducing the results

Run every command from the repository root, inside an activated virtual environment. Git
is not needed.

**Environment for ordinary use.** Python 3.12 or later:

```text
python -m venv .venv
.venv\Scripts\activate            # Windows; on Linux or macOS: source .venv/bin/activate
python -m pip install -e ".[gui,dev]"
```

**Environment for exact reproduction.** 64-bit Windows, CPython **3.12.10** and the pinned
environment of `packaging/requirements-windows.txt` (lxml 6.1.3, rdflib 7.6.0, pySHACL
0.40.2, PySide6 6.12.0, …):

```text
py -3.12 -m venv .venv
.venv\Scripts\activate
python -m pip install -r packaging/requirements-windows.txt
python -m pip install --no-deps -e .
python -m pip install pytest
```

**1. Recomputation of the evaluation figures.** Runs the pipeline on both charters and
compares the results, the evaluated and base projects, the generated TEI and RDF and the
report with the distributed files (exit code 0: reproduced).

```text
python evaluation/tools/coverage.py --check
```

**2. Exact reproduction of the generated files.** The four automated reproducibility
checks regenerate their outputs in memory and compare them byte for byte with the
distributed files; exit code 0 means they are reproduced. Byte identity is verified in the
pinned environment; other library versions may serialise some files differently.

```text
python evaluation/tools/coverage.py --check   # the evaluation
python tools/build_examples.py --check        # the example projects
python tools/build_profiles.py --check        # the profile packages
python tools/build_branding.py --check        # the graphic resources
```

**3. Regeneration from the inputs.** Without `--check`, the scripts write their outputs.
To regenerate every output listed in §4 from the inputs, delete the outputs and run, in
this order:

```text
python tools/build_profiles.py
python evaluation/tools/coverage.py
python tools/build_examples.py
```

In the pinned environment the regenerated files are byte-identical to the distributed
ones, and a second run gives the same bytes.

**4. Documentation link checking.**

```text
python tools/check_links.py
```

**5. Software test suite.**

```text
python -m pytest
```

The test suite pins the figures above (`tests/competency/test_reference_guided_evaluation.py`,
`tests/integration/test_examples.py`) and runs the diagnosis scenarios.

**Inspection in the application.** The evaluated projects are also the example projects
`examples/d77/project` and `examples/d93/project`; *File → Open project…* opens them, and
`inspection.md` lists, for every knowledge unit, what to check in the text, the TEI and
the RDF.

## 6. Rights

The transcriptions, reference graphs and ShEx schemas are third-party material and are not
covered by the MIT licence of SemQuill; see [`../NOTICE.md`](../NOTICE.md).
