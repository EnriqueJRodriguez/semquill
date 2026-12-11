# D93 — a compensation (Oviedo, 1348)

A medieval charter (a compensatory acquisition, Oviedo, 1348) annotated with the MCKG configuration: every knowledge unit
that the MCKG reference graph states and the transcription supports (91 units) is
annotated, serialised in TEI and generated as RDF.

## Contents

| Folder | Content |
|---|---|
| `source/D93.txt` | The transcription |
| `profile/mckg-profile.zip` | The MCKG annotation profile |
| `mapping/mapping.json` | The shared MCKG mapping (CIDOC CRM and MCKG source RDF) |
| `shapes/mckg-source.strict.shacl.ttl` | Strict SHACL constraints for the MCKG source RDF |
| `shapes/mckg-extended.shacl.ttl` | The strict constraints followed by the MCKG extension constraints (used by the project) |
| `reference/D93.ttl` | The MCKG reference graph of the charter (109 triples) |
| `project/` | The annotated project, ready to open |
| `expected/` | The TEI and RDF the project gives: `D93.tei.xml`, `D93.ttl` |

The configuration is described in [MCKG configuration](../../docs/mckg-resources.md); its
master files are in [`configurations/mckg/`](../../configurations/mckg/README.md). The files
of this folder are copies made by `tools/build_examples.py`.

**Capabilities shown:** entities with several mentions, properties of persons, relations
between entities (kinship, prosopography, participants in a transaction), a normalised
date, regularised forms beside the written forms, TEI validation and
annotation conservation, RDF generation, SHACL validation and triple-level provenance.

## Open the project

*File → Open project…* → `examples/d93/project`. The profile, its schema, the mapping
and the shapes are inside the project folder, so nothing else has to be chosen.

**Annotate** shows the text with the annotations highlighted, the entities in the
explorer (left) and the card of the selected entity: its properties, relations and
mentions, each with its evidence passage (click it to show the passage).

- **Regularised forms.** On the card of a place, occupation or public office, the row
  *Regularised form*; for a name part, click the property.
- **Normalised date.** On the card of the date, the row *Normalised date*.
- **Kinship.** Each relation gives one triple in the direction annotated; the child and
  spouse relations are annotated explicitly (`ann-d93-r22` … `ann-d93-r25`).

## Generate and validate TEI

**Export → TEI XML** → *Generate and validate TEI*. The TEI is valid against the profile's
schema and conserves every annotation; it is the same as `expected/D93.tei.xml`.
*Save TEI XML…* writes it to a file.

## Generate and validate RDF

**Export → RDF / Turtle** → *Generate and validate RDF* (the mapping and the shapes are
already selected). The result is 108 triples; SHACL conforms; every triple has a
provenance record. The graph is the same as `expected/D93.ttl`. *Save Turtle…* writes
it to a file; *Export → RDF: mapping coverage…* shows how the mapping covers the
annotations.

## Inspect the provenance

In the *RDF triples* tab, select a triple: the annotation and the passage it comes from are
shown; click the passage to go to it in the text.

## Relation to the evaluation

This project is the evaluated D93 project of the
[reference-guided evaluation](../../evaluation/README.md): it reproduces the
103 reference triples of the target units; the 5 other generated triples are
the written forms of places, occupations and offices beside their regularised forms. The
evaluation also provides a checklist per knowledge unit
([`evaluation/d93/inspection.md`](../../evaluation/d93/inspection.md)).

## Annotate it yourself

1. *File → New project…*: document `source/D93.txt`; profile *A profile prepared for the
   project* → `profile/mckg-profile.zip`; *Start annotating*.
2. **Entities.** Select “Alffonso Ferrándiz” → *Create entity* → Person. Select “Fueio” →
   *Create entity* → Place.
3. **Properties.** Select “Alffonso” inside the name → *Add property* → *Given name*.
4. **Relations.** On the person's card, *Create relation* → object *Fueio* → *Residence*.
   The evidence is the passage that mentions both.
5. **Date.** Select the dating clause “veynte e nueve días de mayo, era de mille e
   trezientos e ochaenta e seys annos” → *Create entity* → Date. On its card, *Normalised
   date: not defined* → `1348-05-29` → *Save*.
6. **TEI.** **Export → TEI XML** → *Generate and validate TEI*.
7. **RDF.** **Export → RDF / Turtle** → *Choose mapping…* → `mapping/mapping.json`;
   *Choose shapes…* → `shapes/mckg-extended.shacl.ttl`; *Generate and validate RDF*.

New entities receive identifiers such as `#person-1`, which become
`http://example.org/person-1`. The project in `project/` uses the identifiers of the
reference graph (for example `#D93P157`); an identifier can be changed on the entity card
(*Identifier ▸* → *Change identifier…*).

## Note on the reference graph

The given name of `:D93P142` in `reference/D93.ttl` reads *Taresa*, as in the transcription;
it was corrected by the author of the MCKG graph from *Teresa*.
