# academic-talk-organizer 1.2

Organises a paper or research report into a talk for a stated goal, audience and time, with each slide claim linked
to a verbatim, page-located quote, and builds it as a native PPTX on the supplied template.
`SKILL.md` holds the agent instructions; `reference/README.md` the method, limits and maintenance notes.

- **Inputs:** a case folder with `case.json`, source material (PDF, DOCX, MD, TXT), an optional work order, a template
  (`.pptx`) and, for adapt/edit tasks, a starting deck.
- **Outputs:** `presentation.pptx`, `presentation.pdf`, previews, `deck_plan.md`, `evidence_map.csv`, `speaker_script.md`,
  `qa_prep.md`, `change_log.md`, `result.json`, and a `rebuild/` folder.
- **Run:** `inspect_case.py`, `find_evidence.py`, write `plan.json` and `qa.json`, then `check_plan.py`,
  `build_deck.py`, `render_check.py`, `finalize.py` (all in `scripts/`; `--case`, `--work`, `--out` set the paths, `TALK_WORK` for `find_evidence.py`).
  `examples/minimal_example.md` shows the calls and the file shapes.
- **Dependencies:** Python 3.8+ standard library; python-pptx, PyMuPDF, Pillow, LibreOffice, poppler, fontconfig and
  tesseract are used when present.
- **Limits:** no visual judgement of the design; unusual figure layouts become recorded placeholders; PDF export needs
  LibreOffice.
- **Reuse and extend:** storyline patterns are in `reference/narrative_patterns.md`; the role-to-layout mapping is
  `pick_layout` in `scripts/build_deck.py`.
