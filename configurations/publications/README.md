# Publications configuration (synthetic)

A small configuration for scholarly publications, independent of the MCKG configuration.
It is used by the example [`examples/publications`](../../examples/publications/README.md).

| File | Content |
|---|---|
| `profile.json` | Profile `scholarly-publications` (schema `tei_linked.rng`). Master source. |
| `tei_linked.rng` | Relax NG schema of the profile (copy of the bundled schema). |
| `publications-profile.zip` | Profile package, built by `tools/build_profiles.py`. |
| `mapping.json` | schema.org mapping. Master source. |
| `shapes.ttl` | SHACL shapes: every article has one headline, one publication year and at least one author, who is a person. Master source. |

**Annotation types.**
- Entities: researcher, publication, institution.
- Properties of a publication: title, year.
- Relations: author of (researcher → publication), affiliated with (researcher →
  institution), cites (publication → publication).
- Text markup: date expression, with its normalised date.

New entity identifiers follow the template `#{type}-{n}` (for example `#researcher-1`).

**RDF.** Researchers, publications and institutions become `schema:Person`,
`schema:ScholarlyArticle` and `schema:Organization` under `https://publications.example/`;
names, titles and years become `schema:name`, `schema:headline` and
`schema:datePublished`; the relations become `schema:author`, `schema:affiliation` and
`schema:citation`. Date expressions have no mapping rule and produce no triple.
