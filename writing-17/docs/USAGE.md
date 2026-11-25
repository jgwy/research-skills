# Usage, environment, limits, maintenance

## Install

Copy the skill directory anywhere (default path `/skills/weekly-skill`). Nothing to install for the core:
`scripts/mmtool.py` needs only Python ≥ 3.8 standard library. Optional tools raise quality and are used when present:

| need | used for | first choice → fallbacks |
|---|---|---|
| PDF text | PDF material | `pdftotext` (poppler) → PyMuPDF (`fitz`) → `pypdf` |
| PNG/PDF preview | rendered map | `matplotlib` (CJK font auto-discovered) → `rsvg-convert` / `cairosvg` / `inkscape` / headless Chromium / Playwright / LibreOffice from the SVG → `dot` (graphviz) from `mindmap.dot` |
| report `.docx` | `mindmap_report.docx` | `python-docx`; without it only `mindmap_report.md` is written |
| other office formats | `.doc/.pptx/.xlsx` material | `soffice --headless --convert-to pdf`, then `init --material` |

The SVG and all editable formats are always written by the standard library alone.

## CLI

```
python3 scripts/mmtool.py init  [--case /input/case.json] [--material FILE_OR_DIR]... [--work /app/work] [--out /app/output] [--force]
python3 scripts/mmtool.py build [--outline WORK/map.outline.md] [--work /app/work] [--out /app/output] [--final]
python3 scripts/mmtool.py demo  DIR        # runs init+build on examples/synthetic (EXAMPLE ONLY) into DIR/work, DIR/output
```

- `init` writes the `result.json` skeleton first (status `partial`, every `output_contract` key, `case_id` copied
  verbatim), then reads every file next to `case.json` (and `--material` extras), skipping its own artifacts
  (`*.outline.md`, `mindmap*`, `evidence_map*`, `result.json`). It writes to `WORK/mm/`: `digest_NN.md` (≤ 7000 chars
  each, so agent tools do not truncate a read), `references.md` (reference lists, optional reading),
  `number_ledger.tsv`, `material_index.json`, `state.json`; and `WORK/map.outline.md` from the mode template.
  `--force` overwrites an existing result.json skeleton (otherwise a finished result is never clobbered).
- `build` is idempotent: run it after every outline edit. It prints one status line, ERROR/WARN findings, FAIL
  requirements, uncited number-rich units, sections without citations and auto-repairs. `--final` is accepted for
  scripted last builds (the `demo` uses it); status rules are the same.
- `build` merges `map.outline.part*.md` files with the main outline (see OUTLINE_FORMAT §3b) and, if `init` never
  ran, runs it first with the default inputs.
- Without a case.json, `init` reads `/input` (if present) and `--material` paths only; it never scans the working
  directory, and the work/output directories are always excluded.
- PDF input also yields `mm/<pdf>.layout.txt` (column layout) and `mm/tables_NN.md`: every "Table N." block with
  its columns and the unit ids to cite (added to the required reading so table cells are read once).
- Image files are OCR'd into `<image>-ocr` units: whole-figure text plus each quadrant separately
  (`[top-left region] ...`), so panel statistics stay next to their panel letter.
- If the material describes an observational / cross-sectional design, init prints a DESIGN NOTE and the build warns
  (`causal_edge_observational`) on increases / decreases / causes edges.
- After 600 s the build prints a TIME GUARD telling the agent to stop; result.json is valid after every build.
- Locators: material.json paragraphs keep their own ids (`S01-P012`); PDF units are `p<page>.<n>`; docx `s<n>`;
  md/txt `<file>-s<n>`; csv/tsv rows `<file>#r<n>`. When both material.json and the PDF exist, PDF units are kept as
  secondary locators only.

## Outputs (`--out`)

| file | what | editable in |
|---|---|---|
| `mindmap.xmind` | XMind (content.json for XMind 2020+, content.xml for XMind 8), relationships, notes with sources | XMind |
| `mindmap.mm` | FreeMind/Freeplane, typed arrowlinks with labels, notes | FreeMind, Freeplane |
| `mindmap.opml` | outline with `_note` sources | OmniOutliner, Workflowy, MindNode, most outliners |
| `mindmap.md` | heading/bullet outline with markmap front matter | any editor, markmap, Obsidian |
| `mindmap.mmd` | Mermaid `mindmap` | Mermaid live editor, GitHub, Notion |
| `mindmap.dot` | graphviz with cross-links | text editor, graphviz |
| `mindmap.drawio` | the rendered layout as draw.io shapes and edges | diagrams.net |
| `mindmap.svg/.png/.pdf` | preview; PDF adds an overview page + one page per branch when > 45 nodes | — |
| `evidence_map.csv` | node/relation → source id → quote → verification status | spreadsheet |
| `mindmap.json` | full model (nodes, relations, evidence, findings) | — |
| `mindmap_report.md/.docx` | purpose, files, legend, outline with sources, evidence table, gaps/conflicts, confirmations, checks, change log | Word / editor |
| `map.outline.md` | copy of the source outline | editor; rebuild with `build --outline` |
| `result.json` | contract keys + `checks`, `coverage`, `uncertainty`, `run_report` | — |

To revise a map later, edit `map.outline.md` and run `build` again: every format is regenerated from it.

## Limits

- The scripts verify that quotes and numbers exist in the cited text; they cannot judge whether the agent picked the
  *important* facts or whether a relation is the right reading. Human review of the map remains necessary
  (the `## confirm` list says where).
- Images are read only through OCR (`tesseract`, eng+chi_sim when installed) into `<image>-ocr` units; reading order
  can mix panels and glyphs can be wrong (e.g. `/` read inside a decimal). Beyond OCR, images are not read by the scripts. Figure content enters the map only through captions or tables in the material,
  (the workflow assumes a text-only model); such nodes cite the
  caption id and the gap is logged.
- Scanned PDFs need OCR (`tesseract`); without it the material is empty and the run says so.
- The layout engine is a deterministic two-sided tree; above ~70 nodes the single page gets dense and the per-branch
  PDF pages are the readable view.
- Number audit compares numbers as written; unit conversions (kPa ↔ N/m²) and spelled-out numbers ("half", "three-fold") are
  not equated, so such nodes must cite the paragraph that states them.

## Maintenance

- Code: `scripts/mmtool.py` (CLI, init/build orchestration, result.json), `mm_io.py` (ingest, locators),
  `mm_outline.py` (parser), `mm_verify.py` (evidence, numbers, lint, coverage), `mm_render.py` (layout, SVG, PNG/PDF),
  `mm_export.py` (editable formats, report).
- Regression check after any change: `python3 scripts/mmtool.py demo /tmp/mmdemo` must print `status=completed`,
  `errors 0`, and produce the outputs whose text versions are in `examples/synthetic/expected/`; compare the PNG by eye.
- Adding a relation type or alias: `RELATIONS` / `REL_ALIASES` in `mm_outline.py`, colour and label in
  `mm_render.py` (`rel_label`).
- Adding a mode: template in `templates/outline_<mode>.md`, role list in `MODE_ROLES` (`mm_verify.py`).
