# MCKG configuration

The MCKG configuration annotates medieval charters following the data model of the
*Medieval Charters Knowledge Graph* (MCKG) and generates RDF in the form of the MCKG
*source RDF*: the Turtle written for a charter before its ingestion into the MCKG
Wikibase. It consists of an annotation profile, a declarative RDF mapping and SHACL
shapes. These are ordinary configuration files: the application contains no MCKG-specific
code.

## 1. Contents

All files are in [`configurations/mckg/`](../configurations/mckg/README.md).

| File | Content |
|---|---|
| `profile.json` | Annotation profile `mckg-categorised`, 49 annotation types. Master source. |
| `tei_values.rng` | Relax NG schema of the profile: the bundled subset of TEI with regularised forms and numbers. Copied from the application. |
| `mckg-profile.zip` | Installable profile package (profile and schema). Built from `profile.json`. |
| `mapping.json` | Declarative TEI → RDF mapping `mckg-charters`. Master source. |
| `shapes/mckg-source.strict.shacl.ttl` | SHACL constraints for the MCKG source RDF (strict mode), adapted from the MCKG ShEx schemas. |
| `shapes/mckg-extension.shacl.ttl` | Additional constraints for the properties of the profile and mapping that the strict shapes do not cover. |

`python tools/build_profiles.py` builds the schema copy and the package from `profile.json`;
`python tools/build_examples.py` copies the package, the mapping and the shapes into the
examples that use them. Both accept `--check`, which compares the files byte for byte.

## 2. Loading and reusing the configuration

**New project.** *File → New project…*: choose the text and, as profile,
`configurations/mckg/mckg-profile.zip`. In the portable distribution the same file is in the
`configurations\mckg\` folder of the application.

**Existing project.** *Profiles → Import profile package…* applies the profile to the open
project. The application refuses the change if an existing annotation would change meaning.

**RDF.** In **Export → RDF / Turtle**, *Choose mapping…* loads `mapping.json` and *Choose
shapes…* loads the shapes. To validate with both shape files at once, use
`mckg-extended.shacl.ttl` from any of the examples `examples/d77`, `examples/d93` or
`examples/prosopography`: it is the strict shapes followed by the extension shapes.

The examples [`examples/d77`](../examples/d77/README.md), [`examples/d93`](../examples/d93/README.md)
and [`examples/prosopography`](../examples/prosopography/README.md) are projects annotated
with this configuration.

## 3. Annotation types

The profile has 49 types in four categories.

**Entities (17).** Person, place, group (institution), date, occupation, public office,
sale, compensation, seizure, production of a document, document, transferred property
(site), price, currency, death, transaction type, participant role.
- Sale, compensation, seizure, production of a document, death and document may be
  recorded without a mention, when the text implies them without naming them.
- A date carries a normalised value: a complete calendar date (YYYY-MM-DD) entered by the
  researcher.
- A place, occupation or public office may carry a regularised form, entered by the
  researcher beside the passage as written.

**Properties of a person (5).** Given name, family name, nickname, title, regnal ordinal.
The value is the passage as written. The first four may carry a regularised form.

**Relations (26).**

| Group | Relations (subject → object) |
|---|---|
| Kinship | father, mother, child, sibling, spouse, relative (person → person) |
| Prosopography | residence, work location (person → place); has occupation (person → occupation); holds office (person → public office); jurisdiction (public office → place); employer (person → person) |
| Death | died (person → death); death before (death → sale, compensation, seizure or production) |
| Transactions | seller, buyers, sales price (sale); transferor, acquirer (compensation); witnesses, notary (sale or compensation); transferred object (sale, compensation or seizure → site); dated (sale, compensation, seizure or production → date) |
| Other events | carried out by (seizure or production → person); has produced (production → document) |
| Amounts | has currency (price → currency) |

The transferred property (site) is an entity that links to its location (*Located at*,
one or more places).

**Text markup (1).** Number: a number written in words, with its value (an integer)
entered by the researcher.

## 4. Constraints on annotations

The profile constrains annotations before any RDF is generated; the application checks
them when an annotation is created and in *Annotate → Check annotation model…*.
- **Owners, subjects and objects.** Each property states the entity type that owns it,
  and each relation its allowed subject and object types (table above).
- **No self-relation.** A relation never links an entity to itself.
- **Single objects.** *Father*, *Mother*, *Notary* and *Has produced* take one object.
- **Entered values.** The normalised date must be a complete calendar date; the value of a
  number must be an integer.
- **Identifiers.** An entity identifier (`@ref`) is written on every mention, property and
  relation of the entity. New identifiers follow the default template `#{type}-{n}`; the
  example projects use the identifiers of the MCKG reference graphs (for example
  `#D77P224`).

## 5. TEI representation

| Annotation | TEI |
|---|---|
| Person, place, group | `<persName ref>`, `<placeName ref>`, `<orgName ref>` |
| Date | `<date when>` (identified by its `xml:id`) |
| Other entities and all properties | `<rs type="…" ref>`, with the type as a fixed `@type` |
| Relations | `<rs type="…" ref corresp>`: `@ref` is the subject, `@corresp` points to the annotations of the objects |
| Regularised form | `<choice><orig>as written</orig><reg>regularised</reg></choice>` inside the element |
| Number | `<num value>` |

Every annotation element has an `xml:id`, which is the annotation identifier. Passages
that cross another annotation are written stand-off (anchors in the text and a copy of
the element in `<back>`); entities without a mention are entries of the register in
`<back>`. The TEI is validated against `tei_values.rng` and its internal references
(`@corresp`) are checked.

## 6. RDF transformation rules

The mapping has one rule per annotation type and five vocabulary rules. Subjects are the
entity identifiers (`@ref`) under the base `http://example.org/`; a date uses its
`xml:id`. Relations produce one triple each, from the subject to the identity of each
linked annotation, in the direction annotated. The last column names the MCKG ShEx schema
(E1–E18) and the MCKG Wikibase property that each rule corresponds to.

| Annotation type (id) | RDF | MCKG |
|---|---|---|
| person (`person`) | `crm:E21_Person` | E1 |
| place (`place`) | `crm:E53_Place`; `crm:P1_is_identified_by` the text and the regularised form | E4 |
| group (`group`) | `crm:E74_Group` | E12 |
| date (`date`) | `crm:E52_Time-Span`; `crm:P82_at_some_time_within` the normalised date (`xsd:date`) | E8 |
| occupation, public office (`occupation`, `office`) | `ex:Occupation`, `ex:PublicOffice`; `crm:P1_is_identified_by` the text and the regularised form | E3, E9 |
| sale (`sale`) | `crm:E96_Purchase`; `crm:P2_has_type` `#Sale` | E17 |
| compensation, seizure (`compensation`, `seizure`) | `crm:E8_Acquisition`; `crm:P2_has_type` `#Compensation`, `#Seizure` | E16 |
| production of a document, document (`production`, `document`) | `crm:E12_Production`, `crm:E31_Document` | E18, E5 |
| transferred property (`site`) | `crm:E27_Site`; `crm:P53_has_former_or_current_location` the place | E6 |
| price (`price`) | `crm:E97_Monetary_Amount`; `crm:P90_has_value` the value of the number inside it (`xsd:integer`) | E7 wdt:P33 |
| number (`number`) | no triple of its own (read by the price rule) | |
| currency, death (`currency`, `death`) | `crm:E98_Currency`, `crm:E69_Death` | E10, E2 |
| transaction type, participant role (`transaction-type`, `participant-role`) | `crm:E55_Type`; the labels of `#Sale`, `#Compensation`, `#Seizure`, `#Witness` and `#Maravedi` come from vocabulary rules (`crm:P1_is_identified_by`) | E11 |
| given name, family name, nickname (`given-name`, `family-name`, `nickname`) | `ex:givenName`, `ex:familyName`, `ex:nickname`: the regularised form if entered, otherwise the text | E1 wdt:P49, P50, P51 |
| title (`title`) | `wdt:P67`: the regularised form if entered, otherwise the text | E1 wdt:P67 |
| regnal ordinal (`regnal-ordinal`) | `ex:regnalOrdinal`: the text | E1 wdt:P66 |
| father, mother, child, spouse (`father`, `mother`, `child`, `spouse`) | `ex:father`, `ex:mother`, `ex:child`, `ex:spouse` | E1 wdt:P57, P58, P59, P56 |
| sibling, relative (`sibling`, `relative`) | `wdt:P60`, `wdt:P61` | E1 |
| residence, work location (`residence`, `works-in`) | `ex:residence`, `wdt:P53` | E1 wdt:P55, P53 |
| has occupation, holds office, employer (`has-occupation`, `holds-office`, `employer`) | `ex:occupation`, `ex:position_held`, `ex:employer` | E1 wdt:P52, P65, P54 |
| jurisdiction (`jurisdiction`) | `ex:applies_to_jurisdiction` | E9 wdt:P64 |
| died, death before (`died`, `death-before`) | `crm:P100_died_in`, `crm:P183_ends_before_the_start_of` | E1 wdt:P35, E2 wdt:P46 |
| seller, transferor (`seller`, `transferor`) | `crm:P23_transferred_title_from` | wdt:P18 |
| buyers, acquirer (`buyers`, `acquirer`) | `crm:P22_transferred_title_to` | wdt:P17 |
| witnesses (`witnesses`) | `crm:P14_carried_out_by` the person; `crm:P14.1_in_the_role_of` `#Witness` on the event | wdt:P14 with role |
| notary (`notary`) | `crm:P14_carried_out_byPQ14.1-Notary` | wdt:P14 qualified as notary |
| carried out by (`carried-out-by`) | `crm:P14_carried_out_by` | E16, E18 wdt:P14 |
| has produced (`produced`) | `wdt:P37` | E18 wdt:P37 |
| sales price, dated, transferred object, has currency (`sales-price`, `dated`, `transferred`, `has-currency`) | `crm:P179_had_sales_price`, `crm:P4_has_time-span`, `crm:P24_transferred_title_of`, `crm:P180_has_currency` | wdt:P43, P6, P19, P44 |

**Written and regularised forms.** Where the MCKG model allows several appellations
(places, occupations, public offices), the rule states both the form as written and the
regularised form. Where it allows one value (given name, family name, nickname, title),
the rule states the regularised form when there is one, otherwise the form as written;
the written form remains in the TEI (`<orig>`).

## 7. Namespaces

| Prefix | Namespace | Use |
|---|---|---|
| `crm:` | `http://www.cidoc-crm.org/cidoc-crm/` | CIDOC CRM classes and properties |
| `ex:` | `http://example.org/` | Local terms of the MCKG source RDF, and the base of resource IRIs |
| `wdt:` | `http://medievalcharterskg.wikibase.cloud/prop/direct/` | Direct properties of the MCKG Wikibase |
| `xsd:` | `http://www.w3.org/2001/XMLSchema#` | Datatypes (`xsd:date`, `xsd:integer`) |

`http://example.org/` is the namespace that the MCKG reference graphs use for the local
terms and resources of the source RDF; the configuration uses it so that the generated RDF
can be compared with them. It is not a persistent namespace. To publish generated RDF
under another namespace, change `base` and `namespaces.ex` in a copy of `mapping.json`;
the strict shapes name `ex:` terms, so they need the same change.

## 8. MCKG conventions

The mapping uses three kinds of terms.
- **CIDOC CRM classes and properties** (`crm:`), where the MCKG source RDF uses them.
- **Local source-RDF terms** (`ex:`): `ex:givenName`, `ex:familyName`, `ex:nickname`,
  `ex:regnalOrdinal`, `ex:father`, `ex:mother`, `ex:child`, `ex:spouse`, `ex:residence`,
  `ex:occupation`, `ex:position_held`, `ex:applies_to_jurisdiction`, `ex:employer`, and the
  classes `ex:Occupation` and `ex:PublicOffice`. All of them occur in the MCKG reference
  graphs. They are not CIDOC CRM or Wikidata terms.
- **MCKG Wikibase properties** (`wdt:`): `wdt:P37` *Has produced*, `wdt:P53` *Work
  location*, `wdt:P60` *Sibling*, `wdt:P61` *Relative* and `wdt:P67` *Title*, used for the
  MCKG properties that have no source-RDF name. Their numbers are local to the MCKG
  Wikibase: `wdt:P53` is unrelated to `crm:P53_has_former_or_current_location` and to the
  Wikidata property P53.

`crm:P14_carried_out_byPQ14.1-Notary` is the source-RDF predicate of the notary in the
reference graphs, a participation qualified by the notary role; it becomes a qualified
`wdt:P14` statement in the MCKG Wikibase. It is not a CIDOC CRM property. The witness role
is stated on the event with `crm:P14.1_in_the_role_of`, as in the reference graphs.

The mapping derives no triple that was not annotated: no inverse (a *Father* relation
gives no `ex:child`) and no symmetric statement (a *Spouse* relation gives one triple).
The other direction is a separate annotation, which may use the same evidence passage.

## 9. SHACL constraints

**Strict source-RDF shapes** (`shapes/mckg-source.strict.shacl.ttl`). One node shape per
MCKG entity class, adapted from the ShEx schemas: Person, Death, Occupation, Place,
Document, Site, MonetaryAmount, TimeSpan, PublicOffice, Currency, Type, Group, Activity,
Acquisition, Purchase and Production. They state the class of each value, the
cardinalities (for example one `crm:P4_has_time-span` and at least one
`crm:P23_transferred_title_from` per purchase; at most one `ex:givenName` per person) and
the datatypes. References to other shapes are written as `sh:class`. Only CIDOC CRM class
IRIs are accepted. The link to the archival document (`crm:P70i_is_documented_in`) is not
required, but its value is checked when stated. Every property shape names its ShEx
source in `rdfs:comment`.

**Extension shapes** (`shapes/mckg-extension.shacl.ttl`). Constraints on the person
properties that use MCKG Wikibase predicates:

| Path | Constraint |
|---|---|
| `wdt:P53` | at most one value, a `crm:E53_Place` |
| `wdt:P60`, `wdt:P61` | each value a `crm:E21_Person` |
| `wdt:P67` | at most one value, `xsd:string` |

The example projects validate with both files together (`mckg-extended.shacl.ttl`).

## 10. Using and adapting the configuration

- **Annotating other charters.** Create a project with `mckg-profile.zip`, annotate, and
  generate RDF with `mapping.json` and the shapes. Entity identifiers may follow the
  default template or any identifiers the project needs (for example those of an existing
  graph).
- **Changing the profile.** *Profiles → Duplicate and customise current profile…* creates an editable
  copy, within the capabilities of the bundled TEI schema
  ([TEI profile capabilities](tei-profile-capabilities.md)). To maintain the configuration
  as files, edit `profile.json` and rebuild the package with `tools/build_profiles.py`.
- **Changing the mapping.** Edit the rules in the *Configuration* workspace, or edit
  `mapping.json` ([technical reference §6](technical-reference.md#6-mapping-language)).
  Rules select TEI elements by name and, for `<rs>`, by `@type`.
- **Changing the shapes.** Any SHACL Core shapes graph in Turtle can be loaded instead.

`tests/integration/test_mckg_mapping_coverage.py` runs every annotation type of the
profile on its own through annotation, TEI, mapping and RDF, and checks the expected
triples, their provenance records and the direction of each relation.
