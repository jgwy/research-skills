# sci-figure-forge 1.3.0

Turns a paper (or other text), a figure workorder and optional data/SVG files into an editable relationship,
mechanism or workflow schematic in which every element is tied to a verbatim source quote.
`SKILL.md` holds the agent instructions; this file is for people who want to run, check or reuse the kit.

- **Inputs:** a folder with `case.json` (task and `output_contract`), the source (PDF, text, HTML, ...), a workorder
  JSON, optional CSV tables and an existing SVG.
- **Outputs:** layered `figure.svg` with live text, PDF/PNG/TIFF by default, EPS on request, a second version with an edit
  record when edits are asked for, `content_map.csv`, `figure_report.md`, `result.json`.
- **Run:** `scripts/figtool.py init`, write `figure.spec.md` (format in `SKILL.md`), `scripts/figtool.py build`;
  paths are set with `FIG_INPUT`, `FIG_WORK`, `FIG_OUT`, `FIG_SPEC`. A runnable example is in `examples/minimal/`.
- **Dependencies:** Python 3.8+ standard library; PyMuPDF, Pillow, poppler, ghostscript, tesseract and other SVG
  converters are used when present, and every fallback is logged.
- **Limits:** heuristic layout (dense graphs need position hints), text width is estimated, figures that exist only
  as images are read through OCR and captions, colours are RGB. Details: `docs/METHOD.md`.
- **Reuse and extend:** entity shapes (`TYPE_STYLE`) and relation glyphs (`REL_STYLE`) are tables in
  `scripts/figrender.py`; checks are in `scripts/figtool.py`. CLI, outputs and maintenance: `docs/USAGE.md`.
