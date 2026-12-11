# Reusable configurations

A configuration tells SemQuill what can be annotated in a domain and how the annotations
become RDF. It is independent of any annotated project: each project carries its own copy
of the configuration it uses.

| Configuration | Content | Description |
|---|---|---|
| [`mckg/`](mckg/README.md) | Annotation profile, RDF mapping (CIDOC CRM and MCKG source RDF) and SHACL shapes for medieval charters | [MCKG configuration](../docs/mckg-resources.md) |
| [`publications/`](publications/README.md) | Annotation profile, schema.org mapping and SHACL shapes for scholarly publications (synthetic) | [publications/README.md](publications/README.md) |

The basic semantic profile, which is the default for new projects, is built into the
application (`src/semquill/profiles/data/basic/`).

## Files of a configuration

| File | Role |
|---|---|
| `profile.json` | The annotation profile: types, categories, constraints, TEI elements. Master source, edited by hand. |
| `*.rng` | The Relax NG schema the profile names: a copy of a schema bundled with the application. |
| `*-profile.zip` | The installable profile package (profile and schema), loaded with *File → New project…* or *Profiles → Import profile package…*. |
| `mapping.json` | The declarative TEI → RDF mapping, loaded with *Choose mapping…* in **Export → RDF / Turtle**. Master source. |
| `shapes*.ttl`, `shapes/` | SHACL shapes, loaded with *Choose shapes…*. Master source. |

The schema copy and the package are built from `profile.json` by
`python tools/build_profiles.py`, which applies the application's own profile checks. The
example projects receive copies of the packages, mappings and shapes made by
`python tools/build_examples.py`. With `--check`, both tools compare the files byte for
byte instead of writing them.

To create a configuration for another domain, see the
[user guide](../docs/user-guide.md) and the
[technical reference](../docs/technical-reference.md) (profiles §4, mapping §6).
