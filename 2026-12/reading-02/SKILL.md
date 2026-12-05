---
name: scientific-figure-table-reader
description: "Use for 科研图表解析 / scientific figure and table reading cases (/input/case.json + material.json + artifacts/*.png). Reads the supplied figure image with pixel+OCR tools (a text-only model cannot see it) - panels, axes, linear/log/dual scales, units, tick calibration, digitised curves, legend, markers, scale bars; parses every literal table verbatim; links captions and text; writes a verified result.json (case_id, status, result, claims, uncertainties)."
---

# Scientific figure + table reader (r02-figparse 1.0.5)

**Tabular measurements.** For structured data, use the declared column names to place object-valued rows. The table parser retains original strings and decodes last-digit uncertainties with a shared scientific exponent. Preserve the table's uncertainty convention and original precision when explaining these fields. Interpret the physical or statistical meaning from the caption.

## Run recipe (do this first; target <= 15 model requests, <= 450 s)

Time goes into model generation, not tools. Keep each turn short; do not re-derive what the scripts already computed.

SKILL_DIR is the directory of this file (normally `/skills/weekly-skill`). Never write inside it; everything goes to
`/app/work` and `/app/output`.

1. **Prepare (1 bash call, < 40 s)** - writes a valid draft `/app/output/result.json` immediately:
   `python3 /skills/weekly-skill/scripts/r02_prepare.py --input /input --work /app/work --out /app/output`
   It verifies image sha256 against the scope, runs the pixel analysis (`scripts/fig_analyze.py`), parses every
   required table verbatim (`scripts/tablelib.py`), finds the figure caption, body mentions and caption-only figures,
   and adds auto-claims and uncertainties. Read its summary.
2. **Read the evidence (2-4 calls)**:
   - `cat /app/output/figures/<image-stem>/figure_digest.md` (axes, scale type, ranges, units, series, legend, markers)
   - `python3 /skills/weekly-skill/scripts/r02_show.py <caption_pid> <mention_pids> --work /app/work`
   - table details if needed: `head -c 3000 /app/output/tables/<pid>.json` (anomalies, units, groups)
   - **You cannot see the image.** `read_image` fails for this model ("does not declare image input"): do not call it,
     and do not write your own PIL/OCR code - the digest already holds the pixel reading. Do not read the scripts'
     source; this file describes their rules.
3. **Optional fix of misread tick labels (only if the digest shows a contradiction)**: write
   `/app/work/overrides.json` as `{"<image file>": {"P1": {"y": {"ticks": [[pixel, value], ...], "scale": "log10",
   "reason": "OCR read '7' for '1' at 1358 px"}}}}` (pixels from the digest), then re-run step 1.
4. **Write `/app/work/interpretation.json` in ONE write** (copy the shape of `/app/work/interpretation.template.json`):
   - `figures[]`: `what_the_image_shows` (from caption + digest only), per panel the axis quantity and unit with
     `unit_source`, `series_mapping` (series id -> legend/curve label, with basis), `not_applicable` (e.g. a photo or
     schematic has no axes/units/data points/error bars: say so explicitly).
   - `claims[]`: 6-10 high-value claims (the script already adds table/axis claims; add trends, comparisons,
     conflicts between text and table, gaps). One sentence per statement. Each has `kind` (trend | comparison | figure_content | table_insight |
     conflict | gap), `statement` (case language), `evidence` (VERBATIM quote <= 25 words from `source_id`, or the
     digest values for pixel readings), `source_id` (paragraph id or image file), `location` (paragraph id / table row
     / panel + pixel box), `basis` (`directly_readable` | `reasonable_inference` | `undeterminable`), `condition`,
     `value`, `unit`, `uncertainty`.
   - `uncertainties[]`: anything not reported, unreadable, conflicting, or needing human review that the draft lacks.
   - `summary`: 3-4 sentences, case language.
5. **Finalize (1 call)**: `python3 /skills/weekly-skill/scripts/r02_finalize.py --work /app/work --out /app/output`
   It merges, verifies every claim (source exists, quote is verbatim, every number traceable, basis valid), sets the
   honest `status`, and writes `result.json`, `report.md`, `evidence_map.csv`, `checks.json`. If it prints `FAILED`
   claims, fix them in `interpretation.json` with one small edit (copy quotes exactly; drop numbers you cannot
   trace, or drop the claim) and run it again - at most 2 loops; do not read the scripts to debug a FAIL. When it
   prints `DONE`, the deliverables are complete: stop immediately with a 3-line summary. Do not add extra files,
   re-check result.json by hand, or start new analyses after `DONE` (each extra turn costs 5-60 s of the 900 s).

If anything crashes, the draft from step 1 is still a valid partial result; report the error in your final message.

## Rules that decide correctness

- **Read accurately.** Use the digest's calibrated scale (linear/log10) and range; never treat a log axis as linear.
  Units come from the axis title (OCR), the caption or body text; if none states a unit write "unit not stated" -
  never "dimensionless". Watch magnitude: mV vs V, 10^-20 m^2, x10^3 in titles, "3.40·105" = 3.40x10^5 (flagged).
- **Extract completely.** Report every panel, axis, tick range, legend entry, series, marker family, scale bar and
  panel letter the digest found; cite the CSV files for digitised points. Distinguish data from non-data marks
  (arrows, panel letters, dashed guide lines).
- **Explain with grading.** Every trend/comparison names its basis: `directly_readable` (value read from table or
  calibrated pixels), `reasonable_inference` (follows from readable values + caption/text), `undeterminable`.
  No y axis -> only relative statements (peak position yes, absolute intensity no).
- **Deliver numbers with precision and error.** Pixel readings are approximate: give value +/- the digest's
  per-pixel resolution (or the CSV `*_err`), rounded to that resolution. Table values are quoted verbatim with
  their unit, including concise uncertainty such as 0.03157(5) = 0.03157 +/- 0.00005.
- **Source fidelity.** Never change a table value or swap columns. Anomalies the script flags (suspected merged
  footnote digits, flattened exponents, missing units) stay verbatim and go to `uncertainties` as conflict /
  needs_human_review.
- **Scope.** Mandatory objects = the listed image(s) + all listed literal tables. Figures that exist only as
  captions are gaps: list them (the draft already does) and never invent their axes, points or error bars.
- **Status.** `answered` when every listed image and table is parsed within stated limits (unreadable items listed);
  `partial` if a listed object is not parsed; `input_error` if a listed file is missing or its sha256 mismatches;
  `insufficient_evidence` if no material is usable. `r02_finalize.py` computes this; do not override it upward.

## Exception handling

| situation | what the tools do | what you write |
|---|---|---|
| photo / schematic / CAD drawing | verdict "photograph" or "schematic", `quantitative_fields_applicable=false` | describe from caption; list not-applicable quantitative fields |
| no numeric tick labels / cropped axis | axis "NOT calibrated" with reason | no pixel values for that axis; uncertainty |
| no y axis (spectra) | y ABSENT | relative intensities only; positions on x still readable |
| log axis | scale log10 with the evidence (fit residual / minor-tick mantissa test) | report decades, never linear interpolation |
| dual y axis | y and y2 calibrated separately | assign series to an axis only if legend/caption says so |
| overlapping same-colour curves | "monochrome trace" warning | label curves only via end labels / caption; flag swaps |
| legend missing or not matched | legend list empty or partial | map series by caption text; else "unmatched" uncertainty |
| OCR misread tick label | RANSAC drops it and reports it | optional override (step 3) |
| missing image / sha mismatch | check FAIL, `input_error` | say which file; parse the rest |
| table without delimiters | structure_confidence none | add `reconstructed_tables` to interpretation.json (finalize checks no token is invented) |
| tesseract missing | warning; no tick values | supply ticks by override only if the values are stated in text; else undeterminable |

## Files

- `scripts/r02_prepare.py` - step 1 driver (inventory, sha256, pixel analysis, tables, captions, gaps, draft result)
- `scripts/fig_analyze.py` - standalone figure reader: `python3 scripts/fig_analyze.py IMAGE --out DIR [--override F]`
- `scripts/figlib.py` - pixel/OCR library (axes, ticks, calibration, log test, series, legend, markers)
- `scripts/tablelib.py` - schema-agnostic material loader and verbatim table parser (units, groups, uncertainty)
- `scripts/r02_show.py` - print paragraphs by id or regex for verbatim quoting
- `scripts/r02_finalize.py` - merge + claim verification + status + report.md / evidence_map.csv
- `scripts/selftest.py` - known-truth question set: draws 6 synthetic charts and scores the reader (scoring sheet in docs/METHOD.md)
- `docs/USAGE.md` - inputs, outputs, field definitions, error conventions, standalone use on any figure
- `docs/METHOD.md` - algorithms, error model, validation results, limits
- `docs/EVIDENCE.md` - synthetic benchmark, fault tests and limits
- `examples/minimal/make_case.py` + `examples/minimal/README.md` - a minimal end-to-end example (synthetic input;
  the output shown is illustrative, NOT a formal case result)
