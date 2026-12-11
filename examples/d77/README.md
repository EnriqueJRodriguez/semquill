# D77 — a sale (1343)

A medieval charter (a sale, 1343) annotated with the MCKG configuration: every knowledge unit
that the MCKG reference graph states and the transcription supports (114 units) is
annotated, serialised in TEI and generated as RDF.

## Contents

| Folder | Content |
|---|---|
| `source/D77.txt` | The transcription |
| `profile/mckg-profile.zip` | The MCKG annotation profile |
| `mapping/mapping.json` | The shared MCKG mapping (CIDOC CRM and MCKG source RDF) |
| `shapes/mckg-source.strict.shacl.ttl` | Strict SHACL constraints for the MCKG source RDF |
| `shapes/mckg-extended.shacl.ttl` | The strict constraints followed by the MCKG extension constraints (used by the project) |
| `reference/D77.ttl` | The MCKG reference graph of the charter (133 triples) |
| `project/` | The annotated project, ready to open |
| `expected/` | The TEI and RDF the project gives: `D77.tei.xml`, `D77.ttl` |

The configuration is described in [MCKG configuration](../../docs/mckg-resources.md); its
master files are in [`configurations/mckg/`](../../configurations/mckg/README.md). The files
of this folder are copies made by `tools/build_examples.py`.

**Capabilities shown:** entities with several mentions, properties of persons, relations
between entities (kinship, prosopography, participants in a transaction), a normalised
date, regularised forms beside the written forms, a number written in words, TEI validation and
annotation conservation, RDF generation, SHACL validation and triple-level provenance.

## Open the project

*File → Open project…* → `examples/d77/project`. The profile, its schema, the mapping
and the shapes are inside the project folder, so nothing else has to be chosen.

**Annotate** shows the text with the annotations highlighted, the entities in the
explorer (left) and the card of the selected entity: its properties, relations and
mentions, each with its evidence passage (click it to show the passage).

- **Regularised forms.** On the card of a place, occupation or public office, the row
  *Regularised form*; for a name part, click the property.
- **Normalised date.** On the card of the date, the row *Normalised date*.
- **Numbers.** *Annotate → Advanced editor (TEI annotations, text markup)* (Alt+4), tab
  *Text markup*: the *Number* annotation on *quaraenta e tres* has the value 43.
- **Kinship.** Each relation gives one triple in the direction annotated; the child and
  spouse relations are annotated explicitly (`ann-d77-r23` … `ann-d77-r26`).

## Generate and validate TEI

**Export → TEI XML** → *Generate and validate TEI*. The TEI is valid against the profile's
schema and conserves every annotation; it is the same as `expected/D77.tei.xml`.
*Save TEI XML…* writes it to a file.

## Generate and validate RDF

**Export → RDF / Turtle** → *Generate and validate RDF* (the mapping and the shapes are
already selected). The result is 133 triples; SHACL conforms; every triple has a
provenance record. The graph is the same as `expected/D77.ttl`. *Save Turtle…* writes
it to a file; *Export → RDF: mapping coverage…* shows how the mapping covers the
annotations.

## Inspect the provenance

In the *RDF triples* tab, select a triple: the annotation and the passage it comes from are
shown; click the passage to go to it in the text.

## Relation to the evaluation

This project is the evaluated D77 project of the
[reference-guided evaluation](../../evaluation/README.md): it reproduces the
126 reference triples of the target units; the 7 other generated triples are
the written forms of places, occupations and offices beside their regularised forms. The
evaluation also provides a checklist per knowledge unit
([`evaluation/d77/inspection.md`](../../evaluation/d77/inspection.md)).

## Annotate it yourself

Follow the steps of [`../d93/README.md`](../d93/README.md#annotate-it-yourself) with the
files of this folder. For example: select “viendo” → *Create entity* → *Sale (event)*;
select the seller's name → *Create entity* → Person; on the sale's card, *Create relation*
→ *Seller*.

## Note on the reference graph

The class of the price in `reference/D77.ttl` (`:D77payment a crm:E97_Monetary_Amount`) was
corrected by the author of the MCKG graph from the IRI `crm:E97_MonetaryAmount`, which is
not a CIDOC CRM class.
