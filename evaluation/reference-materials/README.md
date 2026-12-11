# Reference materials

Input material of the reference-guided evaluation ([`../README.md`](../README.md)). The
example projects [`../../examples/d77/`](../../examples/d77/README.md) and
[`../../examples/d93/`](../../examples/d93/README.md) carry copies of the transcriptions and
reference graphs. These files are third-party material, not covered by the MIT licence of
SemQuill; see [`../../NOTICE.md`](../../NOTICE.md).

| File | Content | SHA-256 |
|---|---|---|
| `D77.txt` | Transcription of a sale (1343) | `0d83f297c3031c00fff3d2af6d74699f45c54e161df8df08124225b6155f7ac4` |
| `D93.txt` | Transcription of a compensation (Oviedo, 1348) | `23a1aa6e103e50087b05dd65ab6702aaa502b1fe5d5de1cce316c60af48d6523` |
| `D77.ttl` | MCKG reference graph of D77 (133 triples) | `d16eab6d21062cb30bcc0625a0c5cbfff408f595e282310a4a5e5a29fbeef7b0` |
| `D93.ttl` | MCKG reference graph of D93 (109 triples) | `3622a4d0e70dfbc292cac0f79353d17dbe27fc76b36e4d98c91897e4e4b45c94` |
| `E1.shex` … `E18.shex` | MCKG ShEx schemas: Person (E1), Death (E2), Occupation (E3), Place (E4), Document (E5), Site (E6), MonetaryAmount (E7), TimeSpan (E8), PublicOffice (E9), Currency (E10), Type (E11), Group (E12), GivenName (E13), FamilyName (E14), Activity (E15), Acquisition (E16), Purchase (E17), Production (E18) | |

**Transcriptions.** Documents 77 and 93 of the documentary collection edited by Felpeto
Cueva (2023); the originals are parchments of the Archivo del Monasterio de San Pelayo de
Oviedo, Fondo San Vicente (nº 1627 and nº 1651). Each transcription is one paragraph of
plain UTF-8 text, the form in which SemQuill imports it.

**Reference graphs.** The *source RDF* of the two charters in the MCKG workflow: the
Turtle written before ingestion into the MCKG Wikibase. It uses CIDOC CRM classes and
properties, local terms under `http://example.org/` and a few MCKG Wikibase properties
(`wdt:`). The ShEx schemas describe the corresponding entities of the MCKG Wikibase; the
SHACL shapes of [`../../configurations/mckg/`](../../configurations/mckg/README.md) are
adapted from them for the source RDF.
