# SemQuill graphic resources

The SemQuill logo is a quill drawn as a graph of nodes and edges, in the colours of the
product identity.

| File | What it is | Use |
|---|---|---|
| `semquill-logo-reference.png` | The approved logo (raster original) | Graphic reference; not distributed |
| `semquill-logo.svg` | Complete logo, vector: symbol, *SemQuill*, subtitle, underline, tagline | Documents and print on light backgrounds |
| `semquill-logo.png` | `semquill-logo.svg` rendered at 1192 × 1110, transparent | README, About dialog |
| `semquill-logo-dark.svg` | Complete logo for dark backgrounds (ivory lettering, turquoise edges) | Dark backgrounds |
| `semquill-logo-dark.png` | `semquill-logo-dark.svg` rendered at 1192 × 1110, transparent | Dark backgrounds |
| `semquill-symbol.svg` | The quill alone: nodes, edges, nib and stroke; no text | Application icon, favicon, graphic element |
| `semquill-symbol.png` | `semquill-symbol.svg` rendered at 512 × 512, transparent | Graphic element |
| `semquill-symbol-small.svg` | The quill simplified for small sizes: outline and shaft only, heavier strokes, larger nodes, no lower stroke, turquoise edges | Icon sizes up to 48 px |
| `semquill.ico` | Windows icon: 16, 24, 32 and 48 px from `semquill-symbol-small.svg`; 64, 128 and 256 px from `semquill-symbol.svg` (PNG entries) | Executable, window and taskbar icon |

**Generated files.** The PNG and ICO files are rendered from the SVGs with Qt SVG by
`tools/build_branding.py`, which also writes the copies the application uses at run time
(`src/semquill/gui/resources/`). `python tools/build_branding.py --check` verifies them.

**The SVGs are vector drawings.** No raster image is embedded. The shapes reproduce the
approved PNG: its node positions, edges, nib and strokes were measured on it. The
lettering is converted to outlines, so the logo renders the same without any installed
font:
- *SemQuill* and the tagline: Merriweather Italic (heavy and regular weights);
- *Semantic Annotation Studio*: Montserrat Medium.

Both fonts are under the SIL Open Font License 1.1. No font file is distributed.

**Colours.**

| Colour | HEX | Role in the logo |
|---|---|---|
| Petrol blue | `#174C63` | *Sem*, tagline, inner edges and lower stroke |
| Turquoise | `#318D90` | Outer edges, inner nodes |
| Antique gold | `#BC924C` | *Quill*, outer nodes, nib, underline |
| Ivory | `#F5F2EB` | Lettering of the dark variant |

The subtitle is a neutral grey (`#55595C`; `#D8D4CC` in the dark variant), as in the
approved PNG.

The application's own controls keep their colours; the identity is used for the logo
and the icon only.
