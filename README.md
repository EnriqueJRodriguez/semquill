<p align="center">
  <img src="assets/branding/semquill-logo.png" alt="SemQuill — Semantic Annotation Studio" width="320">
</p>

# SemQuill — Semantic Annotation Studio

*From textual evidence to structured knowledge.*

SemQuill is an open-source, configurable desktop application for the semantic annotation
of texts. The researcher records entities, their properties and the relations between
them, each with the passage of the text that is its evidence. SemQuill serialises the
annotations as TEI, transforms the TEI into RDF with a declarative mapping, validates both
layers, and keeps every generated statement traceable to the passage it comes from.

```text
text → semantic annotation → TEI ──(Relax NG)──→ valid TEI
                               ↓ declarative mapping
                              RDF ──(SHACL)──→ validation results
                               ↓ provenance
          source passage ← annotation ← TEI node ← RDF triple / resource
```

**The problem it addresses.** Publishing what a text says as Linked Data usually requires a
TEI encoding, a transformation to RDF and checks against a data model, each with its own
code or expert tools, and the link between a statement and its evidence in the text is
easily lost. In SemQuill the researcher works with the meaning of the text; what can be
annotated and how it becomes RDF is set by configuration files (an annotation profile, a
mapping and SHACL shapes), not by programming.

## Main capabilities

- **Semantic annotation** constrained by a profile: entities with one or more mentions or
  without a mention, properties, relations and text markup, each with its evidence
  passage; overlapping passages; values entered by the researcher (normalised dates,
  regularised forms beside the written form, numbers written in words); integrity checks.
- **TEI serialisation** with stable `xml:id`s, Relax NG validation against the profile's
  schema, and a check that every annotation is conserved in the TEI.
- **Declarative RDF generation** from the TEI, with a mapping edited in the application or
  as JSON, and a coverage report of the mapping.
- **Provenance** of every generated resource and triple, linking it to its mapping rule,
  TEI element, annotation and passage; a triple-level traceability indicator.
- **SHACL validation** with provenance-based diagnostic guidance: each result is traced to
  the passages, annotations and mapping rules involved.
- **Reusable configurations**: profiles, mappings and shapes are files that can be shared,
  imported and customised.
- **Local desktop application**: no server, database or network connection; a portable
  Windows distribution needs no Python installation.

## Download

The portable Windows distribution, `SemQuill-0.1.0-win64.zip`, and its SHA-256 checksums
are published with each release on the
[Releases page](https://github.com/EnriqueJRodriguez/semquill/releases) of the repository.

1. Unpack the archive.
2. Run `SemQuill.exe`.

The archive also contains the four example projects, the reusable configurations, the
documentation and the licence texts of the bundled software. To check an installation, run
`SemQuill.exe --self-test report.json`: it drives the bundled examples through the
application, writes a JSON report and exits with code 0 when every step passes.

## Installation from source

Python 3.12 or later:

```text
python -m venv .venv
.venv\Scripts\activate            # Windows; on Linux or macOS: source .venv/bin/activate
python -m pip install -e ".[gui,dev]"
semquill                          # or: python -m semquill.gui
```

The interface needs the `gui` extra (PySide6); the rest of the package does not depend on
Qt. Building the portable distribution is described in the
[technical reference](docs/technical-reference.md#8-build-and-distribution).

## Getting started

1. **Create a project.** *File → New project…*: choose a UTF-8 text and a profile (the
   built-in basic semantic profile, or a profile package such as
   `configurations/mckg/mckg-profile.zip`).
2. **Annotate.** Select a passage and use *Create entity* (Ctrl+E), *Link to entity*
   (Ctrl+L), *Add property* (Ctrl+Shift+P) or *Create relation* (Ctrl+Shift+R). Only what
   the profile allows is offered.
3. **Export TEI.** **Export → TEI XML** → *Generate and validate TEI*, then *Save TEI XML…*.
4. **Export RDF.** **Export → RDF / Turtle** → *Choose mapping…*, optionally *Choose
   shapes…*, then *Generate and validate RDF*, which reports coverage, SHACL conformance
   and traceability; then *Save Turtle…*.
5. **Save.** *File → Save project*. A project is a plain directory that can be moved.

The [user guide](docs/user-guide.md) describes every workspace.

## Example projects

Four annotated projects, each with its text, configuration, ready project and expected TEI
and RDF ([`examples/`](examples/README.md)):

| Example | Content |
|---|---|
| [`examples/d77/`](examples/d77/README.md) | A medieval charter, a sale (1343), with the MCKG configuration |
| [`examples/d93/`](examples/d93/README.md) | A medieval charter, a compensation (1348), with the MCKG configuration |
| [`examples/prosopography/`](examples/prosopography/README.md) | A synthetic text: kinship, names, titles, offices, occupations, residence and work location |
| [`examples/publications/`](examples/publications/README.md) | A synthetic text about researchers and articles, with a schema.org mapping |

To open one, choose *File → Open project…* and its `project/` folder; the profile, mapping
and shapes are inside the project.

## Reusable configurations

[`configurations/`](configurations/README.md) contains the master files of the
configurations used by the examples: the MCKG configuration for medieval charters
(described in [MCKG configuration](docs/mckg-resources.md)) and the publications
configuration. A new domain is configured with a profile, a mapping and shapes; see the
[user guide](docs/user-guide.md) and the [technical reference](docs/technical-reference.md).

## Documentation

| Document | Content |
|---|---|
| [User guide](docs/user-guide.md) | The workspaces of the application, step by step |
| [Technical reference](docs/technical-reference.md) | Architecture, annotation model, project format, profiles, TEI serialisation, mapping, validation, provenance, build |
| [Specification](docs/specification.md) | Goals, requirements, use cases and design decisions |
| [TEI profile capabilities](docs/tei-profile-capabilities.md) | What a customised TEI profile may contain |
| [MCKG configuration](docs/mckg-resources.md) | The MCKG profile, mapping and shapes |
| [Evaluation](evaluation/README.md) | The reference-guided evaluation and its reproduction |

## Reproducing the evaluation

The reference-guided evaluation on two medieval charters with the MCKG reference graphs is
in [`evaluation/`](evaluation/README.md), with its inputs, scripts, results and
reproduction instructions. With one shared annotation profile and declarative RDF mapping:

| Charter | Target knowledge units represented | Reference triples reproduced | Generated triples (all with provenance records) | SHACL |
|---|---:|---:|---:|---|
| D77 | 114/114 | 126/126 | 133 | conforms |
| D93 | 91/91 | 103/103 | 108 | conforms |

```text
python evaluation/tools/coverage.py --check
```

recomputes the evaluation and compares it with the distributed results.

## Development

```text
python -m pytest
```

runs the test suite: unit and integration tests of the core, competency scenarios and the
evaluation, and interface tests (offscreen; skipped without PySide6). The generated
resources are checked against their sources with `tools/build_profiles.py --check`,
`tools/build_examples.py --check`, `tools/build_branding.py --check` and
`evaluation/tools/coverage.py --check`; `tools/check_links.py` checks the documentation
links. Problems and proposals can be reported through the issue tracker of the repository,
with the SemQuill version (*Help → About*), the operating system and the steps that
reproduce the problem.

## Citation

If you use SemQuill, please cite it using the metadata in [CITATION.cff](CITATION.cff). The
software is archived in Zenodo: [10.5281/zenodo.25102133](https://doi.org/10.5281/zenodo.25102133)
(all versions) and [10.5281/zenodo.25102134](https://doi.org/10.5281/zenodo.25102134)
(version 0.1.0).

## Licence

SemQuill is released under the MIT licence; see [LICENSE](LICENSE). The documentary
transcriptions and the MCKG reference graphs and ShEx schemas included for the evaluation
are third-party materials under their own licences, and the portable distribution bundles
third-party software; see [NOTICE.md](NOTICE.md).
