# MCKG configuration

Annotation profile, declarative RDF mapping and SHACL shapes for medieval charters,
following the data model of the Medieval Charters Knowledge Graph (MCKG). The full
description (annotation types, constraints, TEI, RDF rules, namespaces, shapes and how to
adapt them) is in [`docs/mckg-resources.md`](../../docs/mckg-resources.md).

| File | Content |
|---|---|
| `profile.json` | Profile `mckg-categorised`: 49 annotation types (17 entities, 5 properties, 26 relations, 1 text markup). Master source. |
| `tei_values.rng` | Relax NG schema of the profile (copy of the bundled schema). |
| `mckg-profile.zip` | Profile package, built by `tools/build_profiles.py`. |
| `mapping.json` | Mapping `mckg-charters`: one rule per annotation type and five vocabulary rules. Master source. |
| `shapes/mckg-source.strict.shacl.ttl` | SHACL constraints for the MCKG source RDF (strict mode), adapted from the MCKG ShEx schemas. |
| `shapes/mckg-extension.shacl.ttl` | Additional SHACL constraints for the properties that use MCKG Wikibase predicates. |

The projects of [`examples/d77`](../../examples/d77/README.md),
[`examples/d93`](../../examples/d93/README.md) and
[`examples/prosopography`](../../examples/prosopography/README.md) use this configuration;
their `shapes/mckg-extended.shacl.ttl` is the strict shapes followed by the extension
shapes.
