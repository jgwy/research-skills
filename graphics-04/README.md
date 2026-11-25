# route-figure 1.6.0

Draws apparatus, process-flow and technical-route figures from a line-based spec in which stages, parts, connections
and numbered steps cite the source text. `SKILL.md` holds the agent instructions; this file is for people.

- **Inputs:** a folder with `case.json`, the methods text (PDF, DOCX, text, ...), a figure workorder JSON, optional
  CSV tables or an SVG to edit.
- **Outputs:** layered SVG with live text, draw.io and Graphviz files, PNG, PDF, content map (CSV), layout (JSON), a report,
  and `result.json` with checks C01-C14; after `edit`, a second version with an element-level edit record.
- **Run:** `scripts/rf.py init`, write the spec (`docs/SPEC_FORMAT.md`), `scripts/rf.py build`, `scripts/rf.py edit`.
  Paths: `RF_INPUT`, `RF_WORKDIR`, `RF_WORK`, `RF_OUT`. A runnable example is in `examples/minimal/`.
- **Dependencies:** Python 3.8+ standard library; matplotlib (PNG/PDF), Pillow, poppler, PyMuPDF, pdfplumber, tesseract
  and other SVG converters are used when present and logged.
- **Limits:** layered, orthogonal layout without physical geometry; long edges in wrapped layouts may cross a node
  (reported); quote checks do not prove the interpretation. Details: `docs/METHOD.md`.
- **Reuse and extend:** add node or edge types in `scripts/rf_spec.py`; legend and checks pick them up.
