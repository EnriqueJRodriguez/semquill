# Reference-guided evaluation of D77 and D93: criteria

This evaluation asks whether SemQuill can annotate, serialise and generate the knowledge
that charters D77 and D93 state, within the semantic scope of the MCKG model.

The inventories (`d77/inventory.json`, `d93/inventory.json`) and these criteria were
fixed before any annotation, profile or mapping was changed for this evaluation, and
before any coverage figure was computed. The evaluation target (last section) was adopted
after an initial measurement over all in-scope units.

## Sources inspected

| Source | Path |
|---|---|
| Transcriptions | `reference-materials/D77.txt`, `reference-materials/D93.txt` |
| Reference graphs | `reference-materials/D77.ttl`, `reference-materials/D93.ttl` |
| MCKG constraints (ShEx) | `reference-materials/E1.shex` … `E18.shex` |
| Profile and mapping | `configurations/mckg/profile.json`, `configurations/mckg/mapping.json` |
| Initial annotated projects | `d77/initial-project/`, `d93/initial-project/` |

## Knowledge units

A knowledge unit is one statement that a reader of the charter can identify:

| Kind | One unit is |
|---|---|
| `entity` | the existence of one person, place, occupation, office, site, monetary amount, currency, group or event, with its MCKG class |
| `property` | one value of one property of one entity (a given name, a family name, a nickname, a title, a native label, an identifier, a regnal ordinal) |
| `relation` | one relation between two entities; a relation and its inverse (*father*/*child*, the two *spouse* statements) are one unit, because they state one fact |
| `participation` | one participant of one event, with its role when the text gives it |
| `event-type` | the type of one event |
| `date` | the date of one event, as written and as a calendar date |
| `quantity` | one numeric value (an amount of money) |
| `normalisation` | one regularised form that differs from the written form (see below) |

Name parts follow the MCKG model: given name and family name are separate units. Toponyms
that are part of a personal name (*Pero Nieto de la Pobla*, *Gonçalo Prieto de Lena*) are
name parts, not place mentions.

## Scope

A unit is **in scope** (`"scope": "in"`) when the MCKG model (E1–E18) has a class or
property for it, whether or not the reference graph states it, and the transcription
states it. These units form the denominator.

The other units are listed with their reason and are not in the denominator:

| Scope | Meaning |
|---|---|
| `outside-model` | stated by the text, but the MCKG model has no class or property for it (boundaries of plots, fractional shares, penalty and warranty clauses, place containment, place of issue, registration) |
| `external` | not in the transcription: archival metadata generated at ingestion (document, shelfmark, *is documented in*), as clarified by the MCKG researcher |
| `editorial` | added by the editor of the reference graph from knowledge outside the text (the regnal ordinal *XI*) |
| `uncertain` | the text does not settle it (an ambiguous referent, a resource without any mention, a value that contradicts the text) |
| `withdrawn` | not supported by the reference graph used; kept with its reason for the record |

**Not inferred from names.** A predicate or attribute is not taken to be external
metadata because of its name; each exclusion cites the passage (or its absence) that
justifies it.

## Classification of the reference statements

Every triple of each reference graph is assigned to exactly one unit, with one category:

| Category | Meaning |
|---|---|
| `explicit` | states information the text gives explicitly, in its written form |
| `normalisation` | states documented information in a regularised form (capitalisation, lemma, modern spelling, calendar date, number written in words) |
| `auxiliary` | an RDF structure needed to represent a unit (the type node of an event, the time-span node, the class of a vocabulary node) |
| `external` | metadata outside the document |
| `editorial` | an enrichment or interpretation by the editor |
| `identification` | an identification or serialisation decision (which resource a mention denotes; an IRI or class spelling) |
| `uncertain` | its documentary grounding is doubtful |

The partition is checked by `tools/coverage.py`: every reference triple belongs to
exactly one unit.

## Written and regularised forms

The written form is always kept. Where the reference graph (or the MCKG model) gives a
regularised form that differs from it, the inventory has two units: the written form
(the MCKG *native label* of occupations, offices, given and family names is "the exact
orthographic form attested in a specific charter", MCKG paper §3.2.1; wdt:P69) and the regularised form (`normalisation`).
A place has no native label in the model, only an identifier: its regularised name is
the identifier, and the written form is the evidence.

## Equivalences

Two values or resources are equivalent only when this list says so:

| Equivalence | Justification |
|---|---|
| A generated resource IRI and a reference IRI for the same unit, when the identifier is a serialisation choice (the time-span node of a dated event) | Checked: same classes and literal values, one-to-one |
| The calendar date entered by the researcher and the reference date | Same `xsd:date` value; the conversion from the Spanish era is a normalisation the profile records explicitly (`date/@when`) |

No other difference is treated as equivalence: a capitalised or lemmatised form is a
separate `normalisation` unit, not the same value.

## Evaluation target

The **target units** are the in-scope units that the reference graph states: units with
at least one reference triple. This scope was adopted by the researcher (2026-12-08) after
an initial measurement over all in-scope units, to focus the evaluation on the knowledge
represented in the existing MCKG graphs rather than on an exhaustive representation of
the documentary content. Units that only the transcription states (places, an earlier sale, a
seizure, the production of the charter…) remain in the inventory but are not annotated
for this evaluation. When the configuration states a non-target unit anyway (the written
form of a label beside its regularised form, both `crm:P1_is_identified_by` in the
alignment), that unit is listed in `representation.json` so that no generated triple is
unexplained, and it is reported apart.

## Levels measured for each target unit

| Level | Satisfied when |
|---|---|
| annotated | the annotations that carry the unit exist in the evaluated project, with every value the unit needs |
| TEI | those annotations are serialised as TEI elements with their `xml:id`, the TEI is valid against the profile schema, every pointer resolves and the annotations are conserved when the TEI is read back |
| RDF | every triple that represents the unit is generated and traced, by provenance, to one of those annotations |

Generated triples outside the expected representations of all units are reported.

The denominator is not adjusted after the measurement to reach a figure. The transcriptions
are not modified.
