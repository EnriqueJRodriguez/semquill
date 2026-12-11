# Publications — a synthetic, non-historical domain

A short text about a researcher, two articles and a citation, written for this example and
annotated with the publications configuration, which is independent of the MCKG
configuration. The researcher, the university and the articles are invented.

## Contents

| Folder | Content |
|---|---|
| `source/publications.txt` | The text (two paragraphs) |
| `profile/publications-profile.zip` | The publications annotation profile |
| `mapping/mapping.json` | The schema.org mapping |
| `shapes/shapes.ttl` | SHACL shapes: an article has one headline, one year and at least one author, who is a person |
| `project/` | The completely annotated project (14 annotations), ready to open |
| `expected/` | The TEI and RDF the project gives: `publications.tei.xml`, `publications.ttl` (14 triples) |

The configuration is described in
[`configurations/publications/`](../../configurations/publications/README.md). The profile,
mapping, shapes and project are made by `tools/build_examples.py`.

**Capabilities shown:** a domain defined entirely by configuration: entity types with
generated identifiers (`#researcher-1`, `#publication-1`, …), properties with at most one
value per owner and an integer datatype, relations restricted by subject and object type,
an entity with two mentions, text markup without a mapping rule, and a schema.org mapping.

| Category | Types |
|---|---|
| Entities | Researcher, Publication, Institution |
| Properties of a publication | Title, Year |
| Relations | Author of (researcher → publication), Affiliated with (researcher → institution), Cites (publication → publication) |
| Text markup | Date expression |

## Open the project

*File → Open project…* → `examples/publications/project`. In **Annotate**, the explorer
lists the researcher, the institution and both articles; the first article has two
mentions. The date expression *12 May 2023* is text markup: *Annotate → Advanced editor
(TEI annotations, text markup)* (Alt+4), tab *Text markup*.

## Generate and validate TEI

**Export → TEI XML** → *Generate and validate TEI*. The TEI is valid and conserves every
annotation; it is the same as `expected/publications.tei.xml`.

## Generate and validate RDF

**Export → RDF / Turtle** → *Generate and validate RDF*. The result is 14 triples; SHACL
conforms; every triple has a provenance record. The graph is the same as
`expected/publications.ttl`. *Export → RDF: mapping coverage…* lists the date expression
as an annotation without a mapping rule: it stays in the TEI and produces no triple.

## Inspect the provenance

In the *RDF triples* tab, select a triple: the annotation and the passage it comes from are
shown; click the passage to go to it in the text.

## Annotate it yourself

1. *File → New project…*: document `source/publications.txt`; profile *A profile prepared
   for the project* → `profile/publications-profile.zip`; *Start annotating*.
2. **Entities.** Select “Ada Fernández” → *Create entity* → Researcher. Select “article
   Linked charters (2021)” → *Create entity* → Publication.
3. **Properties.** Select “Linked charters” inside it → *Add property* → Title; select
   “2021” → *Add property* → Year.
4. **Relation.** On Ada's card, *Create relation* → object *Linked charters* → *Author of*.
5. **TEI.** **Export → TEI XML** → *Generate and validate TEI*.
6. **RDF.** **Export → RDF / Turtle** → *Choose mapping…* → `mapping/mapping.json`;
   *Choose shapes…* → `shapes/shapes.ttl`; *Generate and validate RDF*.
