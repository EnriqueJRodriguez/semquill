# Specification

This document describes the goals, architecture, data model, requirements and
competency scenarios of SemQuill, together with the design decisions that
constrain its implementation. The semantic annotation model (entities, properties,
relations, entities without mention), the current project format and the TEI
stand-off serialisation are described in
[`technical-reference.md`](technical-reference.md).

## 1. Goal

A local-first desktop application that lets Digital Humanities researchers turn
scholarly documents into validated Linked Data without writing transformation
code, while keeping every layer traceable back to the source.

```text
Source document
  → visual annotation
  → TEI                      (validated with Relax NG)
  → visual TEI→RDF mapping
  → RDF                      (validated with SHACL)
  → cross-layer traceability back to the source
```

The focus is the integration of the documentary (TEI) and semantic (RDF)
workflows with validation on both layers and provenance across them. No
server, database or network connection is needed for the core workflow.

## 2. Technology

Python 3.12+, lxml (XML, Relax NG), RDFLib (RDF), pySHACL (SHACL), PySide6 /
Qt Widgets (GUI, optional), pytest. Standards functionality is delegated to
these libraries rather than reimplemented.

## 3. Architecture

```text
GUI (PySide6)                       semquill.gui
   ↓
Application services                semquill.project  (Project, persistence)
   ↓
Domain and transformations          domain, importers, profiles, tei, mapping,
                                    rdf, provenance, validation
```

The core (everything outside `gui`) never imports Qt and is fully usable and
testable headlessly. The GUI contains no transformation, validation or
provenance logic.

## 4. Data model

- **SourceDocument** — `id, original_file, media_type, importer_id,
  importer_version, checksum, blocks[]`; immutable.
- **Block** — `id, type (paragraph | heading | list item), text, order,
  source_locator?`.
- **Annotation** — `id, target {block_id, start, end}, type, properties,
  profile_rule_id`. Offsets are Python code-point offsets;
  `block.text[start:end]` is the annotated text. Ids are persistent.
- **EntityRecord** — an entry of the entity register: an entity the text implies
  without naming it (only for types the profile allows), with its identity
  attribute. No passage is invented for it.
- **TEIProfile** — declarative rules (annotation type → TEI element, allowed /
  required attributes) plus an associated Relax NG schema.
- **TEIDocument** — a real lxml tree; annotation id ↔ stable `xml:id`.
- **SemanticMapping** — namespaces and rules (TEI element → RDF class, subject
  IRI, properties from text or attributes). Declarative and edited through the
  GUI; its JSON form is an internal serialisation, not a mapping language.
- **RDF graph** — an `rdflib.Graph`, always generated from TEI, never from
  annotations directly.
- **ProvenanceStore** — `ResourceProvenance (rdf_resource, mapping_rule_id,
  tei_node_id, annotation_id?, source_target?)` and `TripleProvenance (triple,
  …same fields)`. Both are needed: a SHACL violation about a *missing* property
  has no triple to trace.
- **ValidationResult** — `layer, severity, message, target, constraint?,
  trace_targets` plus SHACL terms (focus node, path, value, source shape).
  Relax NG and pySHACL results are adapted into this common form.

## 5. Artifact dependencies

Every artifact is `CURRENT`, `STALE`, `MISSING` or `ERROR`.

```text
annotations / source / profile → TEI → TEI validation
TEI + mapping                  → RDF → provenance
RDF + provenance + shapes      → SHACL validation
```

A change marks every existing downstream artifact `STALE`; a derived artifact
can only become `CURRENT` when all its inputs are current. A stale result is
never presented as current. SHACL non-conformance is a successful validation
(`conforms = false`), not an `ERROR`.

## 6. Functional requirements

Priorities: MUST, SHOULD, COULD. Every requirement is implemented and covered by
automated tests, except FR-IMP-05 (DOCX import) and FR-RDF-06 (JSON-LD and RDF/XML
export).

**Import** — FR-IMP-01 MUST import TXT · 02 MUST preserve the original
unchanged · 03 MUST convert to a format-independent model · 04 MUST preserve
block order · 05 SHOULD import DOCX · 06 SHOULD common importer interface.

**Annotation** — FR-ANN-01 MUST select a source span · 02 MUST assign a
profile-defined type · 03 MUST persistent unique ids · 04 MUST profile-defined
properties · 05 MUST modify · 06 MUST delete · 07 MUST visually distinguish
annotated spans. Discontinuous annotation is out of scope.

**TEI profiles** — FR-PRO-01 MUST load a declarative profile · 02 MUST define
annotation → TEI element rules · 03 MUST define allowed/required attributes ·
04 MUST associate a Relax NG schema · 05 SHOULD add profiles without code
changes · 06 SHOULD create, check, export and import customised profiles in
the GUI within the verified capability contract (see
`docs/tei-profile-capabilities.md`) · 07 SHOULD let a profile fix an
attribute value per annotation type (`@type` on `<rs>`).

**TEI** — FR-TEI-01 MUST generate TEI from source + annotations + profile ·
02 MUST preserve source text · 03 MUST convert annotations per profile ·
04 MUST stable, traceable `xml:id` · 05 MUST properties as TEI attributes ·
06 MUST inspect TEI · 07 MUST export standard XML.

**TEI validation** — FR-TVAL-01 MUST validate against the profile schema ·
02 MUST detect invalid TEI · 03 MUST expose messages · 04 MUST associate errors
with TEI nodes when possible · 05 SHOULD navigate error → source · 06 MUST
revalidate after changes.

**Semantic mapping** — FR-MAP-01 MUST define TEI→RDF mappings without code ·
02 MUST select TEI elements · 03 MUST element → RDF class · 04 MUST subject IRI
generation · 05 MUST text → RDF property · 06 MUST TEI attributes · 07 MUST
configurable namespaces · 08 MUST persist mappings · 09 MUST modify without code
changes · 10 MUST delete rules · 11 SHOULD import/export mappings · 12 SHOULD
restrict a rule to elements whose attribute equals a value (exact selector).

**RDF** — FR-RDF-01 MUST execute the mapping over TEI · 02 MUST generate
resources · 03 MUST generate properties · 04 MUST inspect RDF · 05 MUST export
Turtle · 06 SHOULD JSON-LD / RDF/XML export · 07 MUST regenerate after upstream
changes.

**SHACL** — FR-SVAL-01 MUST import a SHACL graph · 02 MUST validate generated
RDF · 03 MUST show conformance · 04 MUST expose the focus node · 05 MUST expose
the result path · 06 MUST expose severity/message/constraint · 07 MUST
revalidate after RDF changes.

**Traceability** — FR-TRC-01 source span → annotation · 02 annotation → TEI
node · 03 TEI node → mapping rule · 04 resource provenance · 05 triple
provenance · 06 RDF triple → TEI → source · 07 RDF resource → TEI → source ·
08 SHACL violation → source where provenance permits · 09 GUI navigation from
validation results to the source (all MUST).

**Project** — FR-PRJ-01 MUST create a local project · 02 MUST persist
annotations, profile, mapping, shapes · 03 MUST preserve source and checksum ·
04 MUST project format version · 05 SHOULD record application/profile versions
· 06 MUST lossless reopen · 07 MUST regenerate outputs from the saved project.

## 7. Design requirements

DR-01 local-first · DR-02 no-code core workflow · DR-03 open standards
(TEI/XML, RDF, SHACL) · DR-04 standard artifacts usable outside the
application · DR-05 inspectable intermediate artifacts · DR-06 reproducible
saved projects · DR-07 cross-layer provenance · DR-08 modular GUI / core /
import / mapping / validation · DR-09 extensible architecture · DR-10
standalone desktop distribution · DR-11 configuration accessible to expert
users · DR-12 the source is never modified.

## 8. Competency scenarios

- **Scholarly encoding.** TXT → annotation → TEI → Relax NG → valid TEI;
  source preservation, annotation identity, TEI generation and schema
  validation are checked.
- **Configurable semantic mapping.** The same TEI yields
  `persName → schema:Person` under mapping A and `persName → crm:E21_Person`
  under mapping B; only the declarative mapping changes.
- **Validation-driven repair.** source → TEI → RDF → SHACL violation →
  focus node → provenance → TEI → annotation → highlighted source → repair →
  regenerate → SHACL conforms.

- **Controlled profile customisation.** An expert duplicates the
  minimal TEI profile in the GUI editor, defines *Correspondent* (`persName`),
  *Location* (`placeName`) and *Letter date* (`date`) and exports a package; in
  a fresh session a researcher imports it, annotates a letter with the custom
  labels, and obtains TEI valid against the profile's schema, mapped RDF and a
  conforming SHACL report; save/reopen preserves profile and annotations.
- **Rejection of unsupported constructions.** Profiles requesting a
  critical apparatus, an unknown construction, `<app>` as a span or an
  attribute the schema does not allow are rejected with an explicit reason; no
  partial profile is activated and no TEI is generated.

- **Typed references and attribute-aware mapping.** An expert defines
  *Person mention* → `<rs type="person">` and *Place mention* →
  `<rs type="place">` (fixed `@type`, editable `@ref`) with the typed-reference
  schema and exports the profile; a researcher imports it and annotates
  without entering `@type`; two rules select `rs` by exact `@type` and yield
  exactly four triples (`schema:Person` / `schema:Place` with `schema:name`);
  TEI validates, SHACL conforms with no results, and provenance names the
  passage, annotation and matching rule of each resource.
- **Boundaries of typed references.** No cross-matching between selectors; values absent
  from the document match nothing; rules without selectors keep element-only
  behaviour; matching rules are additive; duplicate type ids, elements or
  attributes outside the catalogue, invalid or conflicting fixed values and
  non-exact selectors are rejected without partial activation; profile and
  mapping changes invalidate previous verdicts.

Each scenario is an automated test in `tests/competency/`; the full GUI
walkthrough is `tests/gui/test_demo_workflow.py`.

The reference-guided evaluation on two medieval charters is described in
[`../evaluation/README.md`](../evaluation/README.md).

## 9. Design decisions

- **Inputs are authoritative, outputs are derived.** Projects persist the
  source, annotations, profile, mapping and shapes; TEI, RDF, provenance and
  validation reports are always regenerated.
- **Project directory format:** `project.json`, `annotations.json`,
  `source/<original file>` (verbatim bytes, SHA-256 verified),
  `profile/` (profile + schema copy), optional `mappings/mapping.json` and
  `shapes/shapes.ttl` (checksum verified). Paths are relative, so projects can
  be moved. Version 1 is written unless the project needs a later one: entity
  register entries, visible names of entities or crossing spans need version 2,
  regularised forms version 3. Versions 1 to 3 are read; other versions are
  rejected.
- **Stable identifiers.** Annotation ids (`ann-<uuid>`) are used verbatim as
  TEI `xml:id`; TXT blocks get `b1, b2, …`. Nested spans are nested elements.
  Crossing spans cannot be nested in XML: their passage is delimited in the body
  by two `<anchor/>` elements and the annotation element is written in a
  stand-off list in `<back>`.
- **Profiles and mappings are JSON**; no YAML dependency.
- **Mapping model** (deliberately small): rules select TEI elements by local
  name inside `<text>`; subjects come from an attribute or from `xml:id`;
  values come from text, one attribute, or a constant declared in the rule
  (`"source": "constant", "value": …`), as literals (optionally typed) or
  IRIs. A constant IRI is resolved when the mapping is loaded; it is emitted
  for every selected element and traced to it. A `reference` property
  (a relation between annotations) reads `#id` pointers to other annotations from one attribute
  (`@corresp`) and takes as object the RDF resource the mapping assigns to each
  target element (exactly one identity is required); optional `targets`
  restricts the target elements and `inverse` swaps subject and object.
  Unresolvable references raise a typed `RelationError` (external, broken,
  target without IRI, ambiguous target, relation not allowed); relation
  triples record both ends in their provenance. CURIE prefixes must be declared
  in the mapping. IRI resolution:
  `#frag` → base + frag; `scheme://…` / `urn:…` as is; `prefix:local` expanded;
  anything else fails. No blank nodes. A missing *property* attribute yields no
  triple; a missing *subject* attribute is an error.
- **Provenance records** are kept for every derivation of a resource
  (resource-level provenance) and of a triple (triple-level provenance);
  multiple derivations of the same resource or triple are all kept.
- **SHACL tracing:** an offending triple with triple-level provenance is traced
  through all its provenance records; otherwise the focus node is traced through
  resource provenance (the route for missing properties); if neither exists,
  the result is kept without a source location.
- **SHACL conformance** follows the specification (any result means
  non-conformance); pySHACL's verdict is preserved. Unknown custom severities
  are reported as violations with the original term kept.
- **Freshness and verdict are separate.** A validation report is current,
  stale, missing or failed (artifact state); only a current report has a
  verdict (conforms / does not conform). Non-conformance is a successful
  validation, not an error; stale reports show no verdict and no results.
- **Shape inspection.** The `sh:sourceShape` of a result is resolved by
  identity in the loaded shapes graph (named or blank node) and shown as the
  shape's triples, nested blank-node structures and referencing shapes, in
  Turtle derived from the graph. Unresolvable shapes keep their identifier.
- **Explanations** are given only for `sh:minCount`, `sh:maxCount`,
  `sh:datatype`, `sh:class`, `sh:nodeKind` and `sh:pattern`, and only when the
  result and the shape's parameters provide the information; otherwise only
  the SHACL message is shown.
- **Repair candidates** (read-only; nothing is changed or proposed):
  for a missing value (`sh:minCount`), the resource provenance of the focus
  node gives the mapping rules that produced it; each property of such a rule
  whose predicate is the result path and whose value comes from a TEI
  attribute is a candidate when the annotation's attribute is empty and the
  profile allows it. For a reported value, the attributes whose value produced
  the offending triple are listed as suppliers, never as a certain cause.
  Exactly one established candidate is highlighted; several are offered for
  choice; none is stated. Provenance locations and repair candidates are kept
  as separate lists.
- **Profile capability contract.** Annotation types declare a
  construction; only `inline-span` (what the generator implements) is
  accepted, and the loader rejects any other value instead of ignoring it.
  Configurable elements and attributes come from a catalogue verified for a
  specific schema, identified by SHA-256 (`profiles/capabilities.py`).
  Checks are reported separately: configuration, construction, schema
  compatibility, and representative generation validated with Relax NG.
  None of them proves that every annotated document will be valid.
- **Profile packages** are deterministic ZIPs with exactly `profile.json`,
  `schema.rng` and an optional `README.md`. Import reads in memory, rejects
  other entries, unsafe paths, unknown keys, external schema references and
  schemas without a verified catalogue, and never activates a profile that
  fails any check. Built-in identifiers cannot be reused, nor can an active
  identifier and version with different content.
- **Changing the active profile** (`Project.set_profile`) is refused when an
  existing annotation's type would disappear, change element or construction,
  or carry a property the new rule disallows; otherwise the profile input
  changes and TEI and all downstream artifacts become stale. Customised
  profiles are stored in the project like any profile; `construction` and the
  profile `description` are optional keys, written only when present.
- **Typed references.** The bundled schema `tei_typed.rng` is the minimal
  subset plus `<rs>` (`@type` as a single token, `@ref`), with its own verified
  catalogue. Attribute
  specs may carry a *fixed* value, written by the generator on every element
  of the type and never stored as an annotation property; fixed attributes
  are neither required nor value-listed, only catalogue-fixable attributes
  (`@type`) may be fixed, and changing the fixed value of a type in use is
  refused.
- **Exact attribute selectors.** A mapping rule may carry one
  condition `{"attribute", "equals"}` evaluated on the generated TEI element;
  a missing attribute does not match; no other operators. All matching rules
  apply (additive, unranked); provenance records only rules that matched, one
  record per rule even for identical triples, so repair guidance never uses a
  rule that did not apply.
- **Descriptive profile metadata.** Profile rules (annotation types) and
  their attributes may carry an optional `label` and `description` for
  researchers; they do not affect TEI output and are written only when present.
  Without them the GUI shows
  the TEI names and a generic description; no meaning is inferred from names.
  An attribute's TEI meaning (profile) is presented separately from its use by
  the active mapping (`SemanticMapping.attribute_uses`).
- **Annotation property contexts.** The annotation panel is either in *create
  mode* (no annotation selected: the type selector picks the next type and the
  form shows its attributes, empty) or in *edit mode* (the selector and form
  show the selected annotation's type and stored values; *Apply properties*
  modifies only it). *Annotate selection* is the only creation action. Edit
  mode is left by one shared transition (`AnnotationPanel.leave_edit_mode`),
  reached by changing the type, Esc in the annotation list or properties panel
  (only when no focused control uses the key), a click on empty list space
  (not headers or scrollbars) or any other deselection; it clears the
  selection and enters create mode with the current or chosen type and empty
  fields, and never retypes or overwrites an annotation. Values are never
  carried between contexts; leaving a context whose form holds unapplied
  values (different from the stored ones) asks once per user gesture, and
  declining restores the previous selection, type and values.
- **Documentary origins** (`Project.origin`) are assembled from a provenance
  trace, the annotations, the source and the current TEI only; unknown parts
  stay empty. Every candidate is kept; resource and triple provenance are
  named as such.
- **Verified repair.** After the user fills exactly the field of an
  established missing-value repair candidate, and no other input changes,
  `Project.verify_repair` checks in the current RDF and SHACL report that the
  edit produced the mapped literal (via triple provenance) and that the
  addressed result is gone. Only then is a verified change shown; it is held
  in memory for that report, never persisted, and makes no claim of sole
  causation.
- **GUI offsets:** Qt positions are UTF-16 units; they are converted to
  code-point offsets at the GUI boundary and never stored.
- **Example interpretation:** the minimal TEI profile allows `@when` on
  `persName` (TEI *att.datable*); the mapping of the validation-driven repair
  scenario interprets it as `schema:birthDate`.
