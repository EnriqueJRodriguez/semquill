# Notices

## SemQuill

Copyright (c) 2026 Enrique José Rodríguez Martín. Released under the MIT licence
([LICENSE](LICENSE)). The licence covers the source code, tests, tools, documentation,
profiles, mappings, shapes, synthetic examples and graphic resources of this repository,
except the third-party materials listed below.

The SemQuill logo was drawn for this project; its lettering was converted to outlines
from two fonts under the SIL Open Font License 1.1. No font file is distributed (see
[`assets/branding/README.md`](assets/branding/README.md)).

## Python dependencies

SemQuill does not include the source of its dependencies; they are installed from PyPI.
Licences as declared in the package metadata of the versions pinned in
`packaging/requirements-windows.txt`:

| Package | Use | Licence |
|---|---|---|
| lxml 6.1.3 (with libxml2 and libxslt) | TEI, Relax NG | BSD-3-Clause (libxml2, libxslt: MIT) |
| rdflib 7.6.0 | RDF | BSD-3-Clause |
| pySHACL 0.40.2 | SHACL | Apache-2.0 |
| owlrl 7.6.2 | dependency of pySHACL | W3C Software Notice and License (2015-05-13) |
| prettytable 3.18.0 | dependency of pySHACL | BSD-3-Clause |
| packaging 26.3 | dependency of pySHACL | Apache-2.0 OR BSD-2-Clause |
| wcwidth 0.9.4 | dependency of prettytable | MIT |
| pyparsing 3.3.3 | dependency of rdflib | MIT |
| html5rdf 1.2.1 | dependency of rdflib | MIT |
| PySide6 6.12.0 and shiboken6 6.12.0 (Qt for Python, Qt 6) | graphical interface (optional `gui` extra) | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only |
| pytest | tests only (`dev` extra) | MIT |
| PyInstaller 6.22.3 | builds the Windows distribution | GPL-2.0-or-later with the PyInstaller bootloader exception |

## Windows distribution

The portable Windows archive is built with PyInstaller and bundles, besides SemQuill and
the packages above: the CPython 3.12 runtime (Python Software Foundation License; its
licence file also carries the notices of the components CPython bundles, such as OpenSSL,
libffi, expat and zlib), the Microsoft Visual C++ runtime (`VCRUNTIME140*.dll`,
`MSVCP140*.dll`, redistributable under Microsoft's terms) and the PyInstaller bootloader
(GPL-2.0-or-later with an exception that allows distributing the executable under any
licence).

The licence texts are in the `licenses/` folder of the archive:
- `licenses/Python/LICENSE.txt`: the CPython licence and its third-party notices;
- `licenses/Qt/LGPL-3.0.txt` and `licenses/Qt/GPL-3.0.txt`: the licences under which Qt
  and PySide6 are used (the PySide6 wheels do not include them);
- `licenses/Qt/third-party/`: the notices and licence texts of the third-party components
  of the bundled Qt modules and plugins (including Qt PDF/PDFium and the Mesa llvmpipe
  software renderer `opengl32sw.dll`), as published in the Qt documentation;
- `licenses/Microsoft/Visual-C++-Runtime.txt`: the terms that apply to the Microsoft
  Visual C++ runtime files;
- `licenses/<package>-<version>/`: the licence files of every bundled Python package, as
  shipped in its distribution metadata.

Qt and PySide6 are used under the LGPL-3.0. They are not modified, and they are bundled
as separate shared libraries (`_internal/PySide6/Qt6*.dll`, `pyside6.abi3.dll`,
`_internal/shiboken6/`) that can be replaced by other compatible builds. Their source is
available from https://download.qt.io and https://code.qt.io/cgit/pyside/pyside-setup.git.

## Third-party materials

The documentary transcriptions are reproduced from
Felpeto Cueva (2023). The reference RDF graphs and
ShEx schemas are reused from the Medieval Charters
Knowledge Graph (MCKG).

All third-party materials remain subject to their
respective original licences and are not covered
by the MIT licence of SemQuill.

> Felpeto Cueva, J. (2023). *El archivo de un artesano del siglo XIV: el orfebre Alfonso
> Fernández de Oviedo* [Doctoral thesis, Universidad de Oviedo].
> https://hdl.handle.net/10651/71402

> Álvarez-Fidalgo, J., Rodriguez-Martin, E., & Labra-Gayo, J. E. *Medieval Charters
> Knowledge Graph (MCKG)*, version 1.2.0. Zenodo. https://doi.org/10.5281/zenodo.24079712

> Álvarez-Fidalgo, J., Rodriguez-Martin, E., & Labra-Gayo, J. E. (2026). MCKG: A
> Community-Driven Knowledge Graph on Medieval Charters. *Semantic Web*, 17(6).
> https://doi.org/10.1177/22104968261499445
