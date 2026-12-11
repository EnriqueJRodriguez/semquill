# Examples

Four annotated projects. Each folder contains the text, the profile, the mapping, the
shapes, a ready project and the TEI and RDF that the project gives.

| Example | Text | Configuration | Folder |
|---|---|---|---|
| **D77** | A medieval charter: a sale (1343) | MCKG | [`d77/`](d77/README.md) |
| **D93** | A medieval charter: a compensation (Oviedo, 1348) | MCKG | [`d93/`](d93/README.md) |
| **Prosopography** | A synthetic text: kinship, names, titles, offices, occupations, residence and work location | MCKG | [`prosopography/`](prosopography/README.md) |
| **Publications** | A synthetic text about researchers and articles | Publications (schema.org) | [`publications/`](publications/README.md) |

**Opening an example.** *File → Open project…* and choose the `project/` folder of the
example. The profile, its schema, the mapping and the shapes are inside the project, so
**Export → TEI XML** and **Export → RDF / Turtle** work directly.

**Expected results.**

| Example | Annotations | RDF triples | SHACL |
|---|---:|---:|---|
| D77 | 112 | 133 | conforms |
| D93 | 89 | 108 | conforms |
| Prosopography | 51 | 54 | conforms |
| Publications | 14 | 14 | conforms |

In every example the TEI is valid and conserves the annotations, and every RDF triple has a
provenance record.

D77 and D93 are real historical documents; their transcriptions and reference graphs are
third-party material (see [`../NOTICE.md`](../NOTICE.md)) and their projects are the
evaluated projects of the [reference-guided evaluation](../evaluation/README.md). The
prosopography and publications texts are invented.

The configurations are maintained in [`../configurations/`](../configurations/README.md);
the files of the examples are copies made by `tools/build_examples.py`, whose `--check`
option verifies them byte for byte.
