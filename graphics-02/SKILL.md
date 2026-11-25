---
name: source-bound-figure-kit
description: "Required for every 科研数据图表生成与编辑 (source-bound scientific chart generation and editing) case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Draws or corrects bar/line/scatter/box/heat-map/pie/multi-panel charts from the source data with per-element source mapping, SVG readback checks, editable SVG + PDF + PNG exports and a change record."
---

# Source-bound figure kit (科研数据图表生成与编辑)

**Start here.** Read this whole file before any other tool call on the case, then follow its steps in order with the bundled scripts; do not hand-build the deliverables or write your own generator scripts.

You are given `/input/case.json`, a paper/legend (usually PDF), source data (CSV/XLSX/JSON) and often
`/input/artifacts/figure-workorder.json`. You must deliver a figure that a reviewer can trace back to the data, plus
its editable source. What must hold: values == source, legend/series and axis units correct, entity names exactly
as in the source, editable SVG + exports, a record of sources, versions, edits and exceptions.

Tools (all in `/skills/weekly-skill/scripts/`, stdlib + matplotlib; run with `python3`):

| script | does |
|-|-|
| `inspect_inputs.py` | surveys /input in one call (case, contract, workorder, tables with row numbers, PDF legends) and writes an honest placeholder `/app/output/result.json` |
| `figkit.py render SPEC --out DIR` | data -> figure from a JSON spec; writes `<id>.svg/.pdf/.png`, `<id>_content_map.csv`, `report.json`, `report.md`, `source/` (spec + script + reproduce.sh); prints a short check summary |
| `figkit.py diff OLD NEW` | change record between two spec versions (use for every requested edit) |
| `svg_tool.py inventory/audit/edit` | for an EXISTING SVG: list its texts/colours/bars, convert bar heights back to values via its tick labels, apply byte-preserving edits with a change log |
| `finalize.py` | fills every `output_contract` key of result.json from the reports + your `notes.json` |

Spec format and every option: `references/spec_reference.md`. Journal presets (Nature, Cell, Science, PLOS,
ACS, slide, chinese): `references/style_presets.json`. Worked example: `examples/minimal/`.

## Budget rules (hard)

- 64 model requests, 900 s, 16k tokens per reply. Target: done in <= 25 tool calls and < 8 min.
- No subagents, no web search, no image viewing and no image-reading calls: work from the scripts' text output.
- Do not open the bundled scripts, `references/style_presets.json` or `examples/`: this file and
  `references/spec_reference.md` are all you need; the scripts print what they did.
- If a requested style is not an option in `references/spec_reference.md`, do not search the scripts for one: render
  what the spec supports, apply the remaining cosmetic change with one `svg_tool.py edit` op if it fits, otherwise list
  it in notes `cannot_determine` (with the reason) and finish. Reading kit source uses up the time budget.
- Keep each reply short; write files with one write call each; never paste data tables into replies.
- Bash calls time out at 60 s; tool output over 8 KB is cut, so use the scripts' compact prints.

## Steps

1. **Survey (1 call).** `python3 /skills/weekly-skill/scripts/inspect_inputs.py /input/case.json`
   Read the workorder and the figure legend lines it prints. If you need more text: `grep -n -i "fig.* N" /app/work/text/*.txt` (N = the requested figure number).
   For every sheet it lists each table **block** (range, header rows, shape `long`/`wide`/`summary`, blank cells) and
   a ready `data_source`. A sheet may hold several tables, long or wide, with one or more header lines: use that block's `range`,
   `header_rows` and `wide` (spec_reference "Multi-table sheets") and read the workbook directly - never
   retype values into a CSV when the workbook has them; the content map then cites each value's own cell.
2. **Decide the figure from the sources, not from labels.** Write down (into notes later): which panel/figure, chart type,
   x/series/value columns, whether rows are replicates (aggregate) or summary values (mean + err columns), what the
   error bars mean (s.d./s.e.m./95% CI and n, from the legend), asterisks and P marks copied from the caption
   (never compute or invent P values), unit and scale of the value axis (from the column header/legend), entity names
   spelled exactly as in the paper (gene/protein/species/compound), required language of labels, target journal/size.
   If the data are only in the PDF text/table, first transcribe them to `/app/work/data/<name>.csv` with a
   `source_ref` column (page, table/line) and use `source_ref_col`.
3. **Write the spec** `/app/work/<figure_id>_v1.json` (start from `python3 .../figkit.py template` or the example).
   Put the entity names in `entities` and the extracted text in `source_text_files` so names are checked against the paper.
   Unit conversions go in the data source's `transforms` (logged, the original file is untouched).
   Multi-panel figure: one spec, one panel per requested panel, figure-level `colors` with one colour per
   entity so the same entity has the same colour in every panel.
4. **Render v1:** `python3 /skills/weekly-skill/scripts/figkit.py render /app/work/<id>_v1.json --out /app/output/<id>_v1`
   Read the summary. Fix every `[error]`; for each `[warning]` either fix the spec or keep it with a reason for notes.
   Re-render at most 3 times. `readback_ok` must equal the element count.
5. **Requested edits (source-preserving).** Copy the spec to `<id>_v2.json`, change only what the edit asks, render to
   `/app/output/<id>_v2`, then `figkit.py diff v1.json v2.json > /app/output/<id>_v2/spec_diff.json`. Keep v1.
   **If the case gives an existing chart to check/correct** (supplied SVG):
   a. `svg_tool.py inventory SUPPLIED.svg` and `svg_tool.py audit SUPPLIED.svg --csv SOURCE.csv --col VALUECOL`
      (or `--values v1,v2,...` in bar order) -> wrong bar heights; compare every text (names, units, title)
      with the source table and the legend; note any size or style request.
   b. Correct the supplied SVG IN PLACE (this is the main deliverable: the supplied layout and style are kept):
      one `edits.json` with `text` (spelling, units), `bar_value` (moves the bar top AND its error bar and caps),
      `italic`, `size_mm`, `style` ops, each with a `reason` citing the evidence (file, row, legend sentence), then
      `svg_tool.py edit SUPPLIED.svg /app/output/<name>_corrected.svg edits.json`.
      Never hand-edit path geometry with sed/python; if an error cannot be fixed with these ops, say so.
   c. Verify: `svg_tool.py audit /app/output/<name>_corrected.svg --csv ... --col ...` must give `n_mismatch: 0`.
      Exports: `svg_tool.py preview /app/output/<name>_corrected.svg /app/output` (PDF + 300 dpi PNG).
   d. Also rebuild the figure from the source data with figkit (same look as the supplied file)
      into `/app/output/<name>_rebuilt/`: it carries the element-to-row content map and readback checks.
   e. Describe only defects you verified.

6. **Notes (1 write):** `/app/work/notes.json` with `status`, `summary`, `figure_request`, `entities` (name + where
   found), `decisions`, `edits` (request, v1->v2 files, diff path), `manual_confirmations` (what a human should still
   confirm), `uncertainty`, `material_missing`, `cannot_determine`, `run_failures`. Keep these three exception kinds
   separate: missing material, things that cannot be determined from the material, and tool/run failures.
7. **Finalize (1 call):**
   `python3 /skills/weekly-skill/scripts/finalize.py --case /input/case.json --reports /app/output/<id>_v1/report.json,/app/output/<id>_v2/report.json --notes /app/work/notes.json`
   It prints the six checkpoint results (scientific entities, spatial relations, data encoding, legend/labels,
   editable source, export format). Then `ls -R /app/output` and stop. Final reply: 5-10 lines (what was drawn,
   where, check results, open issues).

## Rules that decide correctness

- Every plotted number comes from a source cell or an aggregation of named rows; nothing is typed by hand into the
  figure. If a value is missing (blank, n.d.), it is not plotted and is listed (figkit does this) - never imputed.
- Error bars: use the legend's definition. If the source gives mean and SD columns, map them (`err`); if it gives raw
  replicates, aggregate (`mean_sd`/`mean_sem`/`mean_ci95`) and set `points: true`. Put the meaning in `err_label`.
- If a dropped cell makes an element's n differ from the legend's n, say so in `err_label` and in notes `uncertainty`; the content map lists the exact cells used (`source_cells`).
- Value-axis label carries the unit as in the source, in () or []. Mismatched units (h vs min, g vs kg, % vs
  fraction) are converted with a logged transform or flagged; never relabel without converting.
- Every axis (heat-map rows/columns too), the colour bar and the legend get a title in the language the workorder
  asks for (`xlabel`, `ylabel`, `colorbar_label`, `legend_title`); data names stay as in the source.
- Legend order = series order; one colour per entity across all panels (figure-level `colors`). Default palette is colour-blind safe.
- Gene symbols, mutant alleles and species italic when the paper italicises them: whole tick labels via
  `italic_labels`, names inside longer labels/legends/titles via figure-level `italic_terms` (e.g. `"lineZ-4"` inside
  `"lineZ-4, batch 9"`). Species binomials: full names as in the source.
- Chinese (or other CJK) labels: use preset `chinese` or keep any preset; figkit finds a CJK fallback font and fails
  loudly if a glyph is missing. Never transliterate or drop CJK text.
- Significance marks: only those stated in the legend/text, each annotation with `source`.
- Do not create a figure the workorder did not ask for; if the request is ambiguous, pick the reading best supported
  by the legend and record the alternative in `uncertainty`.

## Exceptions you must handle

| situation | action |
|-|-|
| column named in workorder not in data | figkit lists close matches; pick the matching column, record the mapping |
| empty / non-numeric / censored (<LOD) cells | not plotted (censored kept as bound and flagged); listed in report |
| values span > 1000x on linear axis | use `yscale: log` or explain |
| long category labels / overlapping text | figkit rotates ticks / moves legend automatically; otherwise shorten via `order` + caption |
| font missing | fallback chain is recorded; `glyph_missing` error means a label would show boxes - change font/preset |
| matplotlib missing | figkit's stdlib SVG fallback (bar/line/scatter) + any available converter; status partial |
| data only in PDF | transcribe to CSV with `source_ref`; mark `manual_confirmations` |
| no data at all for a requested panel | do not draw it; `material_missing` + status partial |

Limits: figkit does not choose statistical tests or compute P values; it draws what the source states. It handles
2D charts (no 3D, maps, chemical structures); schematic/mechanism drawings are out of scope here.
