# Prosopography — a synthetic charter

A short text written for this example, in the style of a medieval charter, annotated with
the MCKG configuration. The persons, places and relations it names are invented.

## Contents

| Folder | Content |
|---|---|
| `source/synthetic-charter.txt` | The text |
| `profile/mckg-profile.zip` | The MCKG annotation profile |
| `mapping/mapping.json` | The shared MCKG mapping |
| `shapes/mckg-extended.shacl.ttl` | The strict MCKG source-RDF constraints followed by the MCKG extension constraints |
| `reference/expected.ttl` | The expected RDF, written by hand from the text (54 triples) |
| `project/` | The annotated project (51 annotations), ready to open |
| `expected/` | The TEI and RDF the project gives: `synthetic-charter.tei.xml`, `synthetic-charter.ttl` |

The configuration is described in [MCKG configuration](../../docs/mckg-resources.md). The
profile, mapping, shapes and project are made by `tools/build_examples.py`; the text and
`reference/expected.ttl` are written by hand.

**Capabilities shown:** the prosopographic types of the MCKG profile on one text.

| Capability | Passage | Annotation type |
|---|---|---|
| Filiation | “fijo de Pero Martínez e de María Gómez”; “es fijo de Sancha Pérez” | *Father*, *Mother*, *Child* |
| Siblings | “Sancha Pérez, su hermana” | *Sibling* |
| Marriage | “Elvira Fernández, muger del dicho Martín Pérez” | *Spouse* |
| Other kinship | “Gonçalo Pérez, nuestro sobrino” | *Relative* |
| Names | “Martín Pérez”, “María Gómez”, … | *Given name*, *Family name* |
| Nickname | “dicho el Royo” | *Nickname* |
| Title | “don Fernando” | *Title* |
| Regnal ordinal | “Fernando el quarto” | *Regnal ordinal* |
| Occupation | “ferrero”, “escrivano” | *Occupation* and *Has occupation* |
| Public office | “rey”, “alcalde del rey en Toro” | *Public office*, *Holds office* and *Jurisdiction* |
| Residence | “morador en Villanueva” | *Residence* |
| Work location | “ferrero en Toro” | *Work location* |

## Open the project

*File → Open project…* → `examples/prosopography/project`. The profile, mapping and shapes
are inside the project folder.

In **Annotate**, select *Martín Pérez* in the explorer: its card shows the given name,
family name and nickname, and the relations occupation, work location, residence, father,
mother, sibling and relative. *Create relation* offers only the relations the profile
allows between the two entities (for example *Residence* and *Work location* from a
person to a place).

## Generate and validate TEI

**Export → TEI XML** → *Generate and validate TEI*. The TEI is valid and conserves every
annotation; it is the same as `expected/synthetic-charter.tei.xml`.

## Generate and validate RDF

**Export → RDF / Turtle** → *Generate and validate RDF*. The result is 54 triples,
isomorphic to `reference/expected.ttl`; SHACL conforms; every triple has a provenance
record. Each relation gives one triple, in the direction annotated: *Elvira → spouse →
Martín* gives `ex:spouse` from Elvira only, and *Martín → father → Pero* gives `ex:father`
only. Values are the text as written (for example the regnal ordinal “quarto”).

## Inspect the provenance

In the *RDF triples* tab, select a triple: the annotation and the passage it comes from are
shown; click the passage to go to it in the text.
