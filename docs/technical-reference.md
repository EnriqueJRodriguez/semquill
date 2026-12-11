# Technical reference

This document describes how SemQuill is built and what each of its artefacts
contains. For how to use the application, see the [user guide](user-guide.md). For
its goals and requirements, see the [specification](specification.md).

## 1. Architecture

The Python package is `semquill` (`src/semquill/`).

```text
gui/          PySide6 desktop interface (the only package that imports Qt)
   ↓
project/      application services: Project, persistence, semantic operations,
              annotation model (workflow), repair guidance, documentary origins
   ↓
domain/       source document, annotations and entity register, TEI profile,
              semantic mapping, artefact states
importers/    TXT → source document
profiles/     profile loader, capability catalogues, profile packages,
              bundled profiles and Relax NG schemas (profiles/data/)
tei/          TEI generator, TEIDocument (lxml tree + traceability maps), reader
rdf/          mapping executor (TEI → RDF + provenance), coverage, Turtle export
provenance/   resource and triple provenance, tracing of validation results
validation/   Relax NG (lxml), pointer check, SHACL (pySHACL), explanations,
              shape inspection, common ValidationResult
```

**The core works without Qt.** The core is everything outside `gui/`. It does not
import Qt; a test checks this in a fresh interpreter. It can be used and tested
headlessly.

**Standards are delegated to libraries:**
- XML and Relax NG: lxml;
- RDF: RDFLib;
- SHACL: pySHACL.

**The core is domain-independent.** No MCKG, CIDOC CRM or other domain vocabulary
appears in it. Domain knowledge lives in profiles, mappings and shapes. A test
checks that the MCKG type names do not occur in the core or the GUI.

**Derived artefacts and their states.**
- **What is derived.** TEI, TEI validation, RDF, provenance and SHACL validation are
  derived artefacts.
- **States.** Each artefact is `CURRENT`, `STALE`, `MISSING` or `ERROR`.
- **Propagation.** A change to an input marks everything downstream `STALE`:
  - annotations or profile → TEI → TEI validation → RDF → provenance → SHACL;
  - mapping → RDF → provenance → SHACL;
  - shapes → SHACL.
- **Stale results are never shown as current.**

## 2. Annotation model

### 2.1 What is stored

**Source.**
- The source is immutable.
- A UTF-8 text file is imported as blocks (`b1`, `b2`, …: paragraphs separated by
  blank lines).
- The original bytes are kept and checksummed.

**Annotations.** Each annotation has:
- an identifier (`ann-…`), which is persistent and is used as the TEI `xml:id`;
- a target (`block_id`, `start`, `end`, as Python code-point offsets);
- a type from the profile;
- properties (TEI attributes);
- optionally a **regularised form** (contract 4): a form of the passage entered by the
  researcher (modern spelling, capitalisation, editorial marks removed). It is never
  derived from the text, never replaces the passage, and is not an identifier.

**Spans.** Spans may nest or cross.

### 2.2 The profile's annotation contract

A *categorised* profile declares `annotation_contract` (1–4) and gives every type a
category, in `semantics`:

| Category | Keys | Meaning |
|---|---|---|
| `entity` | `identity`, `link`, `without_mention`, `values`, `regularised`, `order` | A mention of an entity. The identity attribute (`@ref`) holds the identifier, and mentions with the same identifier are one entity. Without an identity attribute, each mention is its own entity (identified by its `xml:id`). |
| `property` | `owner`, `owners`, `value`, `datatype`, `max_per_owner`, `regularised`, `order` | A value of an entity. The owner attribute holds a copy of the owner's identifier. The value is the passage or one attribute. |
| `relation` | `subject`, `object`, `subjects`, `objects`, `reflexive`, `max_objects`, `order` | A statement between entities. The subject attribute (`@ref`) holds a copy of the subject identifier. The object attribute (`@corresp`) points to the object annotations (`#ann-…`). The relation's own passage is its evidence. |
| `markup` | `order` | Text markup without a semantic role |

**Contract versions.** The supported versions are 1 to 4; a profile declaring another
version is refused. Some keys require a minimum version:

| Key | Minimum contract | Meaning |
|---|---|---|
| `without_mention` | 2 | Entities of the type may exist without a passage |
| entity `values`, datatype `iso-date` | 3 | Attributes of the entity's own element entered by hand (e.g. a date's `@when`); a complete calendar date |
| `regularised` | 4 | An annotation of the entity or property type may carry a regularised form; `check_profile` refuses it unless the schema allows `<choice><orig/><reg/></choice>` in the type's element (`tei_values.rng`) |

**Identifiers.** They are generated from the profile template (default
`#{type}-{n}`).

**Profiles without a contract.** Their types have no category; their annotations are
edited in the advanced editor as TEI elements with attributes.

**Categories are declared, never inferred.** The category of a type is never deduced
from labels, TEI elements, the mapping or the presence of attributes
(`project/workflow.py`).

### 2.3 Entity register and visible names

**Entities without a mention.** Such an entity (allowed only for `without_mention`
types) is an entry of the entity register (`ent-…`):
- it carries the identity attribute like a mention;
- relations point to it when the entity has no mention.

**No passage is invented** for such an entity.

**Visible names.** These are the names shown in the interface. They are kept apart
(entity key → name) and are never exported to TEI or RDF.

### 2.4 Integrity

`check_integrity` and `check_new` (`project/workflow.py`) check an annotation set
against the profile:
- the allowed owners, subjects and objects;
- cardinalities;
- self-relations;
- datatypes;
- dangling pointers.

The semantic operations (`project/semantic.py`) refuse a change before making it. A
refused change changes nothing.

## 3. Project format

A project is a directory. Only authoritative inputs are stored; TEI, RDF, provenance
and validation reports are regenerated.

```text
<project>/
├── project.json            format version, application version, relative paths, checksums
├── annotations.json        annotations; in format 2 also "entities" (register) and "labels";
│                           in format 3 an annotation may have "regularised"
├── source/<file>           original bytes, never rewritten (SHA-256 verified)
├── profile/                profile.json + its Relax NG schema (schema SHA-256 recorded)
├── mappings/mapping.json   the mapping (if any)
└── shapes/shapes.ttl       the shapes (if any; original bytes, SHA-256 verified)
```

**Format version 1.** All paths are relative, so a project directory can be moved.

**Format version 2.** It is written only when the project has:
- register entries;
- visible names;
- or crossing spans.

**Format version 3.** It is written only when an annotation has a regularised form. It
adds the optional `"regularised"` key to annotation entries; a file of format 1 or 2 with
that key is refused.

Every other project is written in format 1 (or 2), byte for byte. All three formats are
read.

**Missing profile.** A project whose profile is not in its directory asks for that
profile, identified by id and version, and for no other.

## 4. Profiles and schemas

**Bundled profiles.**
- **Basic semantic profile** (`basic-semantic`, contract 2): the default for new
  projects.
- **Minimal TEI profile** (`tei-minimal`, without a contract): persons, places,
  organisations and dates as TEI elements; it is not offered for new projects.

**Bundled Relax NG schemas.** All are subsets of TEI, each identified by SHA-256 with
a catalogue of verified elements and attributes:

| Schema | Adds |
|---|---|
| `tei_minimal.rng` | `persName`, `placeName`, `orgName`, `date` with `@ref` / `@when` |
| `tei_typed.rng` | `<rs>` with `@type` and `@ref` |
| `tei_linked.rng` | `@corresp` on `<rs>` (links between annotations) |
| `tei_semantic.rng` | `@ref` on `date`, `<anchor/>`, `<back>` lists for the entity register and overlapping passages |
| `tei_values.rng` | `<choice><orig/><reg/></choice>` as the content of `persName`, `placeName`, `orgName` and `rs` (regularised forms); `<num>` with `@value` (decimal) in inline content (numbers written in words). Used by the MCKG profile. |

**Profile packages.** A package is a deterministic ZIP containing exactly:
- `profile.json`;
- `schema.rng`;
- optionally `README.md`.

**Importing a package.**
- **What is rejected:**
  - any other entry, and unsafe names;
  - unknown keys;
  - external schema references;
  - schemas that are not bundled.
- **Checks:** every capability check must pass (configuration, construction, schema,
  representative validation).
- **Activation** (`Project.set_profile`) is refused if it would change the meaning of
  an existing annotation.

**More detail:** [`tei-profile-capabilities.md`](tei-profile-capabilities.md).

**Configurations.** The profiles of [`../configurations/`](../configurations/README.md)
are built into packages by `tools/build_profiles.py`.

## 5. TEI serialisation

**The text.**
- Each block becomes a `<p>` in `<text><body>`.
- Each annotation becomes the element of its type, carrying:
  - the annotation's properties;
  - the attributes the profile fixes (e.g. `@type`);
  - `xml:id` = annotation id.
- Nested spans are nested elements.

**Crossing spans** cannot be nested in XML.
- **Where the passage is marked:** it is delimited in the body by two anchors
  (`<anchor xml:id="ann-X.start"/>`, `…end`).
- **Where the element goes:** it is written as an item of
  `<back><div type="overlapping"><list>`, with `@corresp` naming the two anchors.

**Entity register entries** are written in `<back><div type="entities"><list>`, with
their visible name as text.

**Regularised forms.** An annotation with a regularised form wraps its content in
`<choice><orig>…</orig><reg>…</reg></choice>`: `<orig>` holds the passage as written,
with any nested annotations, and `<reg>` the form entered by the researcher, e.g.
`<rs type="occupation" ref="#Oc1"><choice><orig>oriz</orig><reg>Oriz</reg></choice></rs>`.
The text of the body outside `<reg>` is still exactly the source
(`tei.document.documentary_text`); the reader recovers the form
(`tei.document.regularised_form`) and the conservation check compares it.

**Numbers.** A number written in words is a text-markup annotation of a type whose
element is `<num>`; its value, entered by hand and checked against the attribute's
datatype, is `@value`: `<num value="43">quaraenta e tres</num>`.

**Without register entries or crossing spans** there is no `<back>`.

**Validation.**
- **Relax NG:** the TEI is validated against the profile's schema (lxml). Errors are
  linked to the TEI node and the annotation.
- **Pointers:** a separate check reports `@corresp` pointers that do not name an
  element of the document (`validation/pointers.py`).

**Conservation is checked separately from validity.** `tei/reader.py` reads the TEI
back, using only the profile. It reports any entity, mention, property, relation,
link or value that was lost or altered.

**Scope of validity.** Validity means validity against the bundled subset schema. It
is **not** a claim of conformance to the full TEI P5 schema.

## 6. Mapping language

**What a mapping is.**
- It is a JSON document (`mapping/serialization.py`, strict: unknown keys fail) with
  `id`, `version`, `base`, `namespaces` and `rules`.
- It is the storage form of the mapping edited in the application, not a general
  mapping language.

**What a rule contains:**

```json
{"id": "relation-child", "element": "rs",
 "match": {"attribute": "type", "equals": "child"},
 "subject": {"source": "attribute", "attribute": "ref"},
 "types": [],
 "properties": [{"predicate": "ex:child", "source": "reference", "attribute": "corresp",
                 "term": "iri", "targets": ["persName"]}]}
```

| Part | Options |
|---|---|
| Selection | `element` (TEI local name inside `<text>`), optional `match` = one exact attribute equality. Every matching rule applies; rules are not ranked. |
| Subject | `attribute` (its value as IRI) or `xml_id` |
| Types | CURIEs asserted as `rdf:type` |
| Property value | `text` (the passage as written: `<reg>` text excluded), `attribute`, `constant` (`value`, stated once per selected element), `regularised` or `reference` |
| Regularised | The regularised form the selected element carries (the `<reg>` of its own `<choice>`). With `"fallback": "text"` the passage as written when there is none; otherwise no triple. |
| Contained element | `"contained": "num"` on a `text` or `attribute` property reads that attribute (or text) of the elements with this TEI name inside the selected element, at any depth; each yields a triple, traced to the contained element (its `xml:id`, annotation and passage) under the selecting rule. An element name only, never a path. |
| Term | literal (optional `datatype`) or `iri` |
| Reference | Reads `#xml:id` pointers from one attribute. The object is the RDF resource that the same mapping assigns to the target element, which must be exactly one IRI. Optional `targets` restricts the target elements; `inverse` swaps subject and object. |

**Prefixes.** CURIE prefixes must be declared in `namespaces`.

**IRI resolution.**
- `#frag` resolves to base + fragment.
- Absolute IRIs are kept as they are.

**There are no blank nodes.**

**Errors.**
- A missing value attribute gives no triple.
- A missing subject attribute is an error.
- An unresolvable reference raises a typed error: external, broken, target without
  IRI, ambiguous, or not allowed.

**RDF is generated from TEI only** (`rdf/executor.py`), never from the annotations.

**Mapping coverage** (`rdf/coverage.py`) reports, for every annotation element and
register entry:
- its status: `transformed`, `selected-without-output` or `no-rule`;
- its triples and resources;
- unresolved pointers.

## 7. Validation and provenance

**SHACL** is run by pySHACL against the project's shapes. The results keep:
- focus node, path, value;
- source shape, constraint component and severity.

pySHACL's own verdict is preserved.

**Provenance records** (`provenance/store.py`).
- **What they record:** every derivation of a generated triple (triple-level provenance)
  and of a generated resource (resource-level provenance): mapping rule, TEI node,
  annotation and source span. They are kept beside the RDF graph, not inside it.
- **For relations:** the target is recorded too.
- **Resource-level provenance is needed** because a violation about a *missing*
  property has no triple to trace.

**Tracing a SHACL result** (`provenance/trace.py`).
- **Through the triple:** an offending triple is traced through every provenance record
  of that triple.
- **Through the resource:** otherwise the focus node is traced through its resource-level
  provenance records.
- **No trace:** otherwise the result keeps no location. None is invented.

**Triple-level traceability indicator.** It is computed over the distinct triples of the
graph: a triple counts as traced if it has at least one provenance record.

**Provenance-based diagnosis: repair guidance** (`project/repair.py`) is read-only. It
names the annotation attribute that the active mapping reads for the property a result
is about; the correction is made by the researcher.

## 8. Build and distribution

**Building.** `packaging/build_windows.py`:
1. runs PyInstaller with `packaging/semquill.spec`, which sets the executable's icon
   (`assets/branding/semquill.ico`) and its Windows version resource (product name,
   description, file and product version, internal and original file name, copyright
   from `LICENSE`);
2. adds, at their repository paths: the README, the licence, the user guide, this
   reference, the specification, the TEI capability audit and the MCKG resources
   (`docs/`); the graphic resources (`assets/branding/`, without the reference PNG);
   `configurations/`; the examples `d93`, `d77`, `publications` and `prosopography`;
3. checks the relative links of every distributed Markdown file: links to repository
   material that is not distributed are rewritten to the repository's address; any
   other unresolved link stops the build;
4. runs the frozen executable's self-test without Python on `PATH`;
5. writes `dist/SemQuill/` and `dist/SemQuill-<version>-win64.zip`.

**One version.** `semquill.__version__` is the only place the version is written. The
Python metadata (`pyproject.toml`, dynamic version), the Qt application, the About
dialog, the version resource and the archive name read it.

**Identity at run time.** The application sets its name (`SemQuill`), its window icon
and, on Windows, an explicit AppUserModelID (`SemQuill.SemQuill`), so that the taskbar
groups its windows under the SemQuill icon. The icon and the logo of the About dialog
are package data (`src/semquill/gui/resources/`), rendered with the files of
`assets/branding/` by `tools/build_branding.py`.

**Pinned versions.** `packaging/requirements-windows.txt` pins the versions used for
the build.

**Not tracked in Git.** `dist/` and `build/` are build outputs.

**Self-test.** `SemQuill.exe --self-test report.json` checks the identity (window
title, icon, About dialog), then drives the bundled examples through the real interface
and writes a JSON report. Exit code 0 means every step
passed.

## 9. Reproducibility

**Generated files are checked byte for byte.**
- **The tools:** every generated file in the repository is produced by a
  deterministic tool with a `--check` mode, which rebuilds it in memory and compares
  bytes.
- **What they produce:**
  - the profile packages (`tools/build_profiles.py`);
  - the example copies (`tools/build_examples.py`);
  - the PNG and ICO graphic resources (`tools/build_branding.py`);
  - the evaluation projects and results (`evaluation/tools/coverage.py`, see
    [`../evaluation/README.md`](../evaluation/README.md)).

**Links are checked.** `tools/check_links.py` reports any relative link of the
documentation that does not resolve.

**Graphs are compared as graphs.** Tests compare RDF by graph isomorphism, never as
Turtle text.

**Line endings.** `.gitattributes` keeps the configurations, the examples, the evaluation
material and the test fixtures byte-exact (`-text`).

## 10. Technical constraints

**Input.** UTF-8 plain text only.

**TEI.**
- **Constructions:** only inline spans over the elements of the bundled catalogues.
- **Schemas:** no ODD and no other schemas.
- **Discontinuous passages** are not supported.
- **Conformance:** validity is against the bundled subset schema, not full TEI P5.

**Mapping.**
- **Selection:** one exact attribute condition per rule.
- **Values:** values come from the text, one attribute (of the selected element or of
  elements contained in it), a regularised form or a constant.
- **No blank nodes,** so qualified statements need a node with its own identifier (e.g.
  `xml_id` subjects).
- **Numbers:** a number is mapped from the `@value` entered by the researcher; the
  application never converts words to numbers. The MCKG profile accepts integers only.

**Annotations.**
- **Changes:** changing an annotation's type, or the ends of an existing relation,
  means deleting and recreating it.
- **Editing:** there is no undo.

**RDF.**
- **Output:** Turtle export only.
- **Provenance:** it is not exported as PROV-O.

**Distribution.**
- **Platform:** the portable distribution is built and tested for Windows.
- **Interface tests:** the interface is tested with simulated Qt events.
