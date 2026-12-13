# Incremental new-literature tracking

Purpose: compares a current window with earlier snapshots or import states and classifies every current record (new, late-indexed, updated, seen). It works offline on the files of one case; it does not call live databases and adds no literature.

- Inputs: `/input/case.json` (instruction and `output_contract`) and the case materials: saved Crossref, Europe PMC,
  PubMed, OpenAlex, Semantic Scholar, arXiv or generic JSON/CSV/TSV responses, citation edge tables, documents (PDF, text,
  HTML, JATS XML).
- Outputs (`/app/output`): `result.json` (every contract key, `sources`, `uncertainties`, `change_records`),
  `candidates.csv`, `all_works.json`, `report.md`, `gain_check.json`, `run_records.json` (+ citation files after `graph`).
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

## Cursor-based subscriptions

For a local transport manifest, put `scripts/page_chain.py` next to the replay program and import `page_chain` and `committed_rows`. A standalone replay can include those two functions directly.

```python
plan = page_chain(manifest, saved_cursors, window_ids)
available = committed_rows(plan, records, receipt="page_id")
```

Map manifest columns to `page`, `window`, `source`, `cursor_in`, `cursor_out` and `status`. Each source begins at its own saved token. Keep window IDs in chronological order and pages in transport order within each window. For other status conventions pass the appropriate success value as the fourth argument. Treat page IDs as unique across sources and windows.

Use `available` for all work-identity lookups, time filters, buffer entries, repairs and edges. Use `plan["accepted"]` to find the earliest window in which a page could supply evidence, `plan["rejected"]` to explain gaps, and `plan["checkpoints"]` to report each window's source cursors. A page that arrived after a gap must start from the last committed token to resume that source. An empty successful page can validly move the token.

Keep an event's capture, its effective date and the reason for any intervening hold together. When a later event is a repair, identify the superseded record explicitly. The caller handles case-specific eligibility, scheduling, aggregation and storage.
