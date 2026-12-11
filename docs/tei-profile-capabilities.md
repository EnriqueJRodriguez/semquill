# TEI profile capabilities

This document states which TEI constructions SemQuill generates and validates, and
therefore what a profile may contain. A customised profile or a profile package can only
use what is listed here as supported; the profile editor shows other constructions as
unavailable, with the reason. SemQuill does not author arbitrary TEI P5 and does not
process ODD files. Code references are relative to `src/semquill/`.

## 1. Constructions

| Capability | Status | Behaviour | Code and tests |
|---|---|---|---|
| Inline span | Supported | An annotation is one contiguous, non-empty range `[start, end)` of one block; the generator wraps exactly that text in the element of the annotation type, with the annotation's properties as attributes and its id as `xml:id`. This is the only construction (`"construction": "inline-span"`). | `domain/annotation.py`, `tei/generator.py`; `tests/unit/test_annotation.py`, `tests/integration/test_tei_generation.py` |
| Several annotations per block | Supported | Emitted in text order. | `tei/generator.py` |
| Nested spans | Supported | A span contained in another is a child element; every inline element of the bundled schemas accepts the others inside it. | `tei/generator.py`; `tests/integration/test_tei_generation.py` |
| Crossing spans | Supported with the stand-off schemas | A passage that crosses another annotation is delimited in the body by two anchors (`<anchor xml:id="ann-X.start"/>`, `…end`) and its element is written in `<back><div type="overlapping"><list>`. Only `tei_semantic.rng` and `tei_values.rng` accept these lists; with another schema, the export reports that the TEI cannot be valid. | `tei/generator.py`, `project/semantic.py`; `tests/integration/test_tei_standoff.py` |
| Entities without a mention | Supported with the stand-off schemas | Entries of the entity register in `<back><div type="entities"><list>`. | `tei/generator.py`; `tests/integration/test_tei_standoff.py` |
| Empty and milestone elements | Not offered | Spans must be non-empty; `<pb/>`, `<lb/>`, `<gap/>` and `<milestone/>` are not generated. | `domain/annotation.py`, `profiles/capabilities.py` |
| Block-level elements | Fixed | Paragraph → `p`, heading → `head`, list item → `item` in `list`; annotations never create or replace blocks. | `tei/generator.py` |
| Namespaces | Fixed | All elements are in the TEI namespace; attributes are unprefixed, except `xml:id`. The mapping selects TEI-namespace elements only. | `tei/document.py`, `rdf/executor.py` |

## 2. Elements and attributes

**Element names.** The loader accepts any XML name, but a customised profile or profile
package may only use the elements of the catalogue verified for its schema; elements
outside it would be caught only by Relax NG validation of the generated TEI.

**Attributes.** Any name except `id` (`xml:id` is generated). A customised profile may only
offer, per element, the attributes of the catalogue. For each attribute the profile states
whether it is required, an optional closed list of values (`values`), an optional datatype
(`datatype`: `string`, `integer`, `decimal`, `date`, `iso-date`, `boolean`, `iri`,
`token`), and an optional label and description. Required attributes, value lists and
datatypes are enforced when an annotation is created, modified or reopened; the schema
checks the values again when the TEI is validated.

**Fixed values.** An attribute marked *fixable* in the catalogue (only `@type`) may be
fixed per annotation type (`"fixed": "person"`). The generator writes it on every element
of the type; it is never an annotation property, so it cannot be required or limited to a
value list. The value must be a token of letters, digits, `.`, `-` and `_` that starts with
a letter, digit or `_`. Changing the fixed value of a type in use is refused.

**Links.** `@corresp` holds `#id` pointers to other annotations of the same document.
Relax NG cannot check them (`anyURI` is not `IDREF`), so TEI validation adds a pointer
check (`validation/pointers.py`): a pointer that does not name an element of the document
is a violation traced to the annotation that holds it. A `@corresp` produces RDF only
through a mapping property with the `reference` value source.

## 3. Bundled schemas and catalogues

Each bundled Relax NG schema is a subset of TEI, identified by its SHA-256 and paired with
a catalogue of verified elements and attributes (`profiles/capabilities.py`). A customised
profile must use one of them; a package whose schema matches none is refused.

| Schema | Elements and attributes | Stand-off lists | Regularised forms |
|---|---|---|---|
| `tei_minimal.rng` | `persName` (`@ref`, `@when`), `placeName` (`@ref`), `orgName` (`@ref`), `date` (`@when`) | no | no |
| `tei_typed.rng` | as minimal, plus `rs` (`@type` fixable, `@ref`) | no | no |
| `tei_linked.rng` | as typed, plus `@corresp` on `rs` | no | no |
| `tei_semantic.rng` | as linked, plus `@ref` on `date`; `<anchor/>` | yes | no |
| `tei_values.rng` | as semantic, plus `num` (`@value`, decimal) | yes | on `persName`, `placeName`, `orgName`, `rs` |

Attribute datatypes in the schemas: `@ref` anyURI; `@when` date, gYear, gYearMonth or
dateTime; `@type` token; `@corresp` list of pointers; `@value` decimal.

The basic semantic profile uses `tei_semantic.rng`; the MCKG profile uses
`tei_values.rng`; the publications profile uses `tei_linked.rng`.

## 4. Regularised forms and numbers

**Regularised forms.** With `tei_values.rng`, an entity or property type declared
`"regularised": true` (annotation contract 4) may carry a form entered by the researcher.
The generator writes it inside the element as
`<choice><orig>as written</orig><reg>regularised</reg></choice>`; `<orig>` keeps the
passage with any nested annotations. The text of the body outside `<reg>` is exactly the
source, and the TEI reader and the mapping's `text` source exclude `<reg>`. Lexical
regularisation is kept apart from identification: `@ref` identifies the entity, and
`@key` is not used. `check_profile` refuses `regularised` on an element whose catalogue
entry does not allow it.

**Numbers.** A text-markup type whose element is `<num>` records a number written in words;
its value, entered by the researcher, is `@value` (`<num value="43">quaraenta e tres</num>`).
A mapping rule reads it with `"contained": "num"`.

Tests: `tests/unit/test_documentary_values.py`,
`tests/integration/test_mckg_mapping_coverage.py`,
`tests/gui/test_documentary_values_gui.py`.

## 5. Checks of a profile

The profile editor and the package import report four separate checks:

1. **Configuration**: the profile is well formed (identifiers, duplicates, required
   fields, labels).
2. **Construction**: every type uses the `inline-span` construction.
3. **Schema compatibility**: every element and attribute is in the catalogue of the
   profile's schema.
4. **Representative validation**: a representative annotation of each type, with and
   without its attributes (and with a regularised form where declared), is generated with
   the real generator and validated with the real schema.

Categorised profiles (annotation contract 1 to 4) are also checked for the consistency of
their categories, owners, subjects and objects (the *semantics* check).

Passing the checks means that the configured constructions can produce valid TEI. The
values entered by researchers are checked again when the TEI of a document is validated.

Tests: `tests/unit/test_profile_capabilities.py`, `tests/unit/test_typed_profile.py`,
`tests/unit/test_profile_contract.py`, `tests/integration/test_profile_package.py`.

## 6. Mapping selection

Mapping rules select TEI elements by local name inside `<text>`, optionally with one exact
attribute condition (`"match": {"attribute": "type", "equals": "person"}`); a missing
attribute does not match. All matching rules apply, and provenance records only the rules
that matched. Two annotation types that share an element and a fixed `@type` are
indistinguishable to the mapping. Tests: `tests/integration/test_attribute_selector.py`,
`tests/competency/test_typed_references.py`,
`tests/competency/test_typed_reference_boundaries.py`.
