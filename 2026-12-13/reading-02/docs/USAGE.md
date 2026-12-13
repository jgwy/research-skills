# Usage, inputs, outputs and field definitions (r02-figparse 1.1.0)

## Requirements

| dependency | used for | if missing |
|---|---|---|
| Python >= 3.9, numpy | everything | required |
| Pillow | image loading, crops, overlay | built-in PNG decoder (8-bit, non-interlaced) loads the image; no overlay/crops |
| scipy | marker (symbol) detection | markers skipped, everything else works |
| tesseract CLI (eng); else rapidocr_onnxruntime | tick labels, axis titles, legend text | warning; calibrate via `--override` with values stated in text, else "undeterminable" (rotated titles need tesseract) |
| matplotlib | only `selftest.py` and the example generator | not needed at case time |

No network access is used. Nothing is written inside the skill directory.

## Inputs (case mode)

`r02_prepare.py --input DIR` scans DIR recursively:
- `case.json`: `case_id`, `task_instruction` (its language sets the report language: Chinese if it contains CJK),
  `output_contract` (its keys are copied into result.json), optional `organizer_supplied_scope`.
- `organizer-supplied-scope.json` (optional, merged with the block in case.json): `required_actual_image_files`
  (`file`, `sha256`) and `required_literal_source_table_ids`. Without a scope, all PNG files and all detected tables
  are processed.
- Material: any other JSON. Every dict carrying an id key (`paragraph_id|para_id|pid|id|block_id|source_id`) and a
  text key (`text|content|body|raw|markdown|html|value`) or a structured table (`rows|cells|table|data`) becomes an item.
  If there is no JSON material but a PDF, page texts from `pdftotext` become items (`file.pdf#pageN`).
- Images: PNG/JPEG/TIFF named in the scope (found by relative path or basename).

## Standalone figure mode (any figure)

```bash
python3 scripts/fig_analyze.py figure.png --out outdir [--override overrides.json] [--max-samples 25]
```
`overrides.json`: `{"P1": {"y": {"ticks": [[pixel, value], ...], "scale": "log10|linear", "reason": "..."}}}` -
use when a tick label was misread (pixels are in the digest / figure_analysis.json).

## Outputs

| file | content |
|---|---|
| `result.json` | `case_id`, `status`, `result`, `claims`, `uncertainties` (+ any other output_contract key) |
| `report.md` | human-readable report: status, reading path, per image the axis table and digitised series, every table verbatim with units, claims with verification, gaps, uncertainties, checks, change log |
| `evidence_map.csv` | claim_id, kind, basis, source_id, location, evidence, statement, verification |
| `checks.json` | every automatic check with PASS/FAIL and detail |
| `tables/<pid>.csv`, `tables/<pid>.json` | verbatim cells; parsed values, units, groups, uncertainty notation, anomalies |
| `figures/<stem>/figure_analysis.json` | full pixel reading |
| `figures/<stem>/figure_digest.md` | the < 4 KB text view of the figure for a text-only model |
| `figures/<stem>/overlay.png`, `panel_P*.png` | audit images: detected frames, ticks, tick values, series ids |
| `figures/<stem>/series_P*_k.csv`, `markers_P*.csv` | digitised points with pixel coordinates and errors |
| `figures/<stem>/data_points.csv` | the extracted data: `panel, object (bar / curve@x_tick), colour_group, legend_label, x, y, y_err, err_bar_low, err_bar_high, pixel_location`; y_err = max(3 px, half line width) in data units; bar error-bar ends are pixel readings, their type (SD/SE/CI) is not in the image |

### `result` fields

- `task_scope`: required images, required table ids, material files, scope note.
- `figures[]`: `file`, `sha256_expected|actual|match`, `pixel_verdict` (quantitative chart | chart-like axes without
  readable ticks | micrograph/photo with scale bar | photograph | schematic), `verdict_basis`,
  `quantitative_fields_applicable`, `caption` {paragraph_id, text}, `body_mentions`, `ocr_text`, `scale_bars`,
  `panels[]` {`panel_id`, `frame_px`, `panel_letter_ocr`, `axes` {x|y|y2: `present`, `scale` (linear|log10),
  `scale_decision`, `tick_labels`, `visible_range`, `resolution_per_px`, `calibration_residual_frac`,
  `rejected_labels`, `title_ocr`, `unit_ocr_guess`, `failure`, `warning`, `note`}, `legend`, `colour_summary`
  (per ink colour: legend label, x span, highest/lowest point in data units), `series` (start/end/extrema, csv,
  reliability), `markers`}, `interpretation` (from the agent).
- `tables[]`: `paragraph_id`, `label`, `caption`, `header`, `columns` (header verbatim, unit, unit_status),
  `parsed_rows` (row label, row unit, group, cells with `raw` + parsed `value`, `decimals`, `plus_minus`,
  `plus_minus_concise`, `value_range`, `comparator`, `unit_in_cell`, `mark`, `flag`), `footnotes`, `format`,
  `structure_confidence`, `anomalies`, `text_mentions`, `percent_crosschecks`, `csv`.
- `unprovided_figures[]`: figures that exist only as captions (gap list; never reconstructed).
- `checks`, `verification_summary`, `status_reason`, `reading_path`, `summary`, `run_report`, `change_log`.

### `claims[]`

`claim_id` (A### from the script, M### from the agent), `kind` (figure_type, caption_fact, axis_reading,
table_structure, table_value, trend, comparison, figure_content, table_insight, conflict, gap), `statement`,
`evidence` (verbatim quote, table cells joined by " | ", or pixel evidence), `source_id` (paragraph id or image
file), `location` (paragraph id, table row/group, panel + pixel frame), `basis` (direct_text, pixel_measurement,
directly_readable, reasonable_inference, undeterminable), optional `condition`, `value`, `unit`, `uncertainty`,
and `verification` {source_exists, quote_verbatim, numbers_traced, basis_valid, status}.

### `uncertainties[]`

`item`, `type` (not_reported, undeterminable, conflict, needs_human_review, not_provided, input_error), `reason`.

## Error conventions (误差口径)

- Pixel readings: error = data units spanned by one pixel at that position (log axes: local), times half the line
  thickness for curves, 1.5 px for symbol centroids, 2 px for colour extrema. Values should be rounded to that
  resolution and written with "≈" / "+/-".
- Calibration quality: `calibration_residual_frac` = max residual of the used tick labels as a fraction of the
  labelled range (pixel-space RANSAC; rejected labels listed).
- Table values: verbatim; uncertainty only as printed (± value, concise notation 0.250(3) = 0.250 ± 0.003,
  parenthetical SD as printed); no unit is invented ("not stated" is not "dimensionless").

## Status values

`answered` all listed objects parsed within stated limits; `partial` a listed object not parsed or interpretation
missing; `input_error` listed file missing or sha256 mismatch; `insufficient_evidence` no usable material.

## Self-check

`python3 scripts/selftest.py --out /tmp/st` draws six known-truth charts (linear, log-y, log-log, dual axis,
x-only spectrum, photo-like) and prints scale/range/series/legend/peak errors. See `docs/METHOD.md` for the
numbers measured at release.

## Maintenance

Version r02-figparse 1.1.0 (2026-11). Single-file modules, standard library + numpy. Extend detection in
`figlib.py`, table rules in `tablelib.py`; re-run `selftest.py` and the examples after every change.
