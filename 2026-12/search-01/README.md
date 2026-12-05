# Literature screening and explainable ranking

Purpose: screens and ranks candidate records against stated criteria, with a criterion check, a reason and a verbatim quote per decision. It works offline on the files of one case; it does not call live databases and adds no literature.

- Inputs: `/input/case.json` (instruction and `output_contract`) and the case materials: saved Crossref, Europe PMC,
  PubMed, OpenAlex, Semantic Scholar, arXiv or generic JSON/CSV/TSV responses, reference-manager exports (RIS, BibTeX,
  MEDLINE), screener-opinion tables, input rankings, the case's protocol/criteria texts, citation edge tables, documents
  (PDF, text, HTML, JATS XML).
- Outputs (`/app/output`): `result.json` (every contract key, `sources`, `uncertainties`, `change_records`),
  `candidates.csv`, `all_works.json`, `report.md`, `run_records.json` (+ citation files after `graph`).
- Run: `SKILL.md` is the agent procedure. By hand: `SK_INPUT=<in> SK_WORK=<work> SK_OUT=<out> python3 scripts/sk.py
  prepare --input <in> --work <work> --out <out>`, then `rank`, optionally `search` / `graph` / `delta` / `coverage`, then
  `finalize`. A worked example with invented records is in `examples/minimal/`.
- Files: `scripts/sk.py` (commands), `scripts/sklib.py` (parsers, dedup, scoring), `scripts/runlog.py` (run records),
  `scripts/selftest.py` (contract-shape self-test), `docs/USAGE.md` (method and limits), `docs/FIELD_MAPPING.md`.
- Requirements: Python 3.8+ standard library; optional `pdftotext` or PyMuPDF for PDF text, graphviz for the graph image.
- Limits: only the supplied material is searched; relevance labels are the agent's judgment checked by the kit; PDFs
  without a text layer are not read.
- Reuse: add a parser for another response format in `sklib.py`, a section in `sk.py` finalize, or a contract key spelling
  in `KEYMAP`; run `python3 scripts/selftest.py` after any change.
