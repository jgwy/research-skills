# Scientific figure and table reader (r02-figparse 1.1.0)

Reads a supplied figure image with pixel and OCR tools, parses the literal tables of the source text, links both to
captions and body text, and writes a verified result with claims, evidence locations and uncertainties. It is written
for agents whose model is text-only: the scripts turn the image into calibrated numbers and a short text digest.

## Inputs and outputs

- Input: `case.json` (`case_id`, `task_instruction`, `output_contract`, optional scope), a material JSON with
  paragraph ids (or a PDF), and PNG/JPEG/TIFF figures.
- Output: `result.json` (`case_id`, `status`, `result`, `claims`, `uncertainties`), `report.md`, `evidence_map.csv`,
  `checks.json`, `tables/` (verbatim cells + parsed values) and `figures/<stem>/` (analysis JSON, digest, overlay,
  digitised series, `data_points.csv`). All fields are defined in `docs/USAGE.md`.

## Run

```bash
python3 scripts/r02_prepare.py  --input /input --work /app/work --out /app/output
python3 scripts/r02_show.py <paragraph_id> ... --work /app/work      # verbatim text for quoting
# write /app/work/interpretation.json from its template (SKILL.md, step 4)
python3 scripts/r02_finalize.py --work /app/work --out /app/output
python3 scripts/fig_analyze.py figure.png --out outdir               # any single figure, no case needed
python3 scripts/selftest.py --out /tmp/st                            # known-truth charts (needs matplotlib)
```

`SKILL.md` holds the agent instructions; `examples/minimal/` builds a small synthetic case. `/skills/weekly-skill` in
the commands is the installed skill folder; use the path of this folder instead when it is installed elsewhere.

## Dependencies

Python >= 3.9 and numpy. Pillow, scipy and tesseract (or `rapidocr_onnxruntime`) are used when present; see
`docs/USAGE.md` for what is lost without each. No network access.

## Limits and reuse

Not a vision model: objects in photographs are not recognised; vertical bars and their error bars are read, but box
plots, stacked or horizontal bars and significance stars are not; touching markers merge. See `docs/METHOD.md` (algorithms, limits) and `docs/EVIDENCE.md` (validation). To extend,
change axis/series detection in `figlib.py` or table rules in `tablelib.py` and re-run `selftest.py`.

## Native source tables and cross-media comparisons

Source CSV/TSV attachments now join the same table inventory as literal manuscript tables. Original headers, raw cells and source line locators survive unit conversion. The chart/table comparison command, mapping fields and unresolved-evidence behavior are described in SKILL.md. This helper can be used independently, or its readings can be placed in the case's required delivery schema.
