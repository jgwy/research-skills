# Usage, dependencies, limits

Version: pathfig 1.0.1 (2026-11). Python >= 3.8, standard library only for the core.

Optional tools, used when present (probed at run time, every fallback recorded in result.json `exceptions`):
- PNG/PDF: rsvg-convert, cairosvg, inkscape (direct SVG renderers) -> matplotlib (reads the SVG through
  pf_export's own SVG reader) -> stdlib PDF writer (Helvetica) + pdftoppm / Ghostscript for PNG -> ImageMagick.
- Text extraction: pdftotext (poppler), PyMuPDF, pdfplumber. PDF checks: pdftotext, pdfinfo, pdffonts.
- PNG inspection: PIL, else a built-in PNG decoder.

Call sequence (see SKILL.md): `init` -> write spec -> `check` -> `build` [-> `svgedit`] -> finalize.
Environment overrides for local use: `PF_INPUT`, `PF_WORK`, `PF_OUTPUT` (defaults /input, /app/work, /app/output).

Local example:
```bash
PF_INPUT=examples/minimal/input PF_WORK=/tmp/pfw PF_OUTPUT=/tmp/pfo python3 scripts/pathfig.py init
cp examples/minimal/spec.json /tmp/pfw/spec.json
PF_INPUT=examples/minimal/input PF_WORK=/tmp/pfw PF_OUTPUT=/tmp/pfo python3 scripts/pathfig.py build /tmp/pfw/spec.json
```

Self-check: `check` verifies quotes, names, compartments, data values and workorder coverage; `build` verifies
exports by pixels and extracted text and runs the edit round-trip. "pass" lines in `compliance_checks` come from
these measurements, never from the agent's own statement.

Limits: the layout is a layered band layout, not a free-form illustrator canvas; very dense networks (> 40 nodes)
should be split. The built-in SVG reader supports rect, circle, ellipse, line, polyline, polygon, path (M L H V C Q Z),
text and matrix/translate/scale/rotate transforms; gradients, markers, clip paths and arcs in third-party SVGs are
ignored when no SVG renderer is installed (recorded as a fallback). Scientific judgement (which interactions the
paper supports) stays with the agent; the scripts only make it traceable and checkable.

Maintenance: vocabularies live at the top of `pf_layout.py` (EDGE_STYLES, NODE_TYPES, COMPARTMENT_STYLE, palettes).
Adding an interaction type = one dictionary entry; the legend picks it up automatically.
