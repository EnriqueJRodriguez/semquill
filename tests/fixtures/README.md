# Test fixtures

Fixed inputs of the test suite. They are kept byte for byte (see `.gitattributes`); the
tests that use them depend on their exact content.

| Fixture | Content | Kind of test |
|---|---|---|
| `lorca-letter/` | A short letter, two alternative mappings of the same TEI (schema.org and CIDOC CRM), a mapping that reads a birth date, and SHACL shapes that require it | Functional: configurable mapping, validation-driven repair (`tests/integration/test_example_lorca.py`) |
| `legacy-correspondence-profile/` | A profile package for historical letters (minimal TEI schema), a letter, a mapping and shapes | Compatibility: profiles without annotation categories, profile customisation, rejection of unsupported constructions |
| `typed-references/` | A profile package with typed references (`<rs type>`), a letter, a mapping with attribute selectors and shapes | Functional: fixed attribute values and mapping selectors |
| `mckg/categorised/` | An MCKG profile with annotation categories (contract 1, linked schema), as file and package | Compatibility: applying a newer MCKG profile to projects annotated with it; TEI conservation |
| `mckg/semantic/` | An MCKG profile with the semantic schema (contract 2), as file and package | Compatibility and functional: entity register, crossing passages, migration |
| `mckg/linked-d93-profile.zip` | Profile package of the initial D93 project of the evaluation | Regression: package export and import (`tests/competency/test_mckg_profile_package.py`) |
| `mckg/typed-d77/` | A D77 project with a typed-reference profile, and an alternative mapping | Compatibility: opening and importing profiles given as JSON or Relax NG files |
| `mckg/linked-d77/` | A D77 project with relation annotations (`@corresp`) | Functional: relation annotations in the interface |
