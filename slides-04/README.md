# template-faithful-academic-deck (tfdeck 1.2.0)

Builds an editable PPTX on a given template's own masters, layouts and placeholders from a paper and, optionally, a
starting deck. `SKILL.md` holds the agent instructions; this file is for people.

- **Inputs:** a folder with `case.json`, the paper (PDF), the template (`.pptx`), an optional slide workorder JSON and
  starting deck.
- **Outputs:** `presentation.pptx`, `presentation.pdf`, page previews, `content_map.json`, `render_record.json`,
  `slide_plan.md`, `result.json`.
- **Run:** `scripts/ppt.py init`, write `plan.md` (format in `SKILL.md`), `scripts/ppt.py build`, and `finish` when the
  export is still running. Paths: `TFDECK_INPUT`, `TFDECK_WORK`, `TFDECK_OUTPUT`. `examples/` shows a fictional plan
  and a result excerpt.
- **Dependencies:** Python 3.8+ standard library (a bundled OOXML writer covers the case without python-pptx);
  python-pptx, PyMuPDF, Pillow, poppler, LibreOffice, fontconfig and tesseract are used when present.
- **Limits:** text capacity is estimated, figure crops can fail on unusual layouts, rendering is LibreOffice rather
  than PowerPoint. Details: `docs/METHOD.md`.
- **Reuse and extend:** layout roles, size ladders and checks are in `scripts/ppt.py`; the stdlib writer is
  `scripts/ooxml_lite.py`.
