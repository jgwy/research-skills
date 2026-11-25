# Field evidence extractor

Extracts a requested field table from one paper. Every field gets a verbatim value, unit, statistic, condition and
comparator, a quote with its paragraph id / page / table cell, and a status: reported, not_reported, source_conflict or
extraction_failed. Scripts index the paper, rebuild tables and verify quotes and numbers; the agent reads and judges.

## Inputs and outputs

- Input folder: `case.json` (with `case_id`), `target-fields.json` (list of `{field_id, name/description, ...}`) and the
  paper (`material.json` with paragraph ids, PDF, text/HTML, CSV, XLSX or DOCX).
- Output folder: `result.json`, `field_table.csv`, `field_table.md`, `extraction_audit.json`
  (field dictionary and status rules in `docs/METHOD.md`).

## Run

```bash
export FX_INPUT=/path/to/input FX_WORK=/tmp/fx/work FX_OUT=/tmp/fx/out     # defaults: /input /app/work/fx /app/output
python3 scripts/fx_prepare.py                       # index, candidate evidence, consistency scan, placeholder result
python3 scripts/fx_show.py --field E1 E2            # evidence per field; --find REGEX for a search
# write answer batches to $FX_WORK/answers/*.json (format in SKILL.md)
python3 scripts/fx_finalize.py                      # verify and write the deliverables
```

`SKILL.md` is the agent entry point; `examples/minimal/` is a synthetic case that runs offline. `/skills/weekly-skill`
in the commands is the installed skill folder; use the path of this folder instead when it is installed elsewhere.

## Dependencies

Python 3.8+ standard library. Optional: `pdftotext` (poppler), PyMuPDF or pdfplumber for PDFs, `openpyxl` for XLSX,
`python-docx` for DOCX. No network.

## Limits and reuse

Figures are read only through captions and text; scanned pages are flagged, not OCRed; retrieval is lexical. Quote and
number checks do not prove that the right value was chosen. Any paper plus field table of the same shape works; to add
a check, extend `consistency_scan` in `scripts/fxlib.py` or the status checks in `scripts/fx_finalize.py`.
