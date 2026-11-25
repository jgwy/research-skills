# bio-pathway-figure (pathfig 1.0.1)

Draws biological mechanism and pathway figures from a JSON spec in which each entity and interaction carries a source
quote that a script verifies. `SKILL.md` holds the agent instructions; this file is for people.

- **Inputs:** a folder with `case.json`, the source text or PDF, a figure workorder JSON, optional data tables and an
  existing SVG to revise.
- **Outputs:** layered SVG with live text and stable ids, PNG and PDF, the spec, an edit round-trip check, and
  `result.json` with the content map and the measured checks.
- **Run:** `scripts/pathfig.py init`, `draft`, write the spec (`docs/SPEC.md`), `check`, `build`; `svgids` and `svgedit`
  revise an existing SVG by element id. Paths: `PF_INPUT`, `PF_WORK`, `PF_OUTPUT`. A runnable example is in
  `examples/minimal/`; its commands are in `docs/USAGE.md`.
- **Dependencies:** Python 3.8+ standard library; SVG renderers, matplotlib, poppler, PyMuPDF, pdfplumber and Pillow
  are probed and used when present.
- **Limits:** layered band layout, best below about 40 nodes; the draft step is a keyword heuristic; a verified quote
  shows that the text exists, not that it was interpreted correctly.
- **Reuse and extend:** glyphs, shapes, compartments and palettes are dictionaries at the top of
  `scripts/pf_layout.py`; the legend follows them. Drawing rules: `docs/RULES.md`.
