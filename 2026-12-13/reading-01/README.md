# Literature document parsing 1.6.0

Turn scientific PDFs into structured reading-order text, tables, captions, equations, references and answers
with page/block locations. Supports text-layer PDFs and OCR fallback for scanned pages. Python 3 with PyMuPDF
is preferred; pdfplumber/poppler and Tesseract are optional extraction/OCR backends. No external service is used.

## Use

Provide `/input/case.json` with the task, output_contract and referenced PDF(s). Load SKILL.md, then run:

```sh
python3 scripts/pa08_prepare.py --input /input --work /app/work --out /app/output
# Read the digest and relevant evidence; write /app/work/answers.json from its template.
python3 scripts/pa08_finalize.py --work /app/work --out /app/output
```

For a long OCR job, repeat prepare with `--wait`. `pa08_find.py` exposes section, table, page and quote lookups.
The finalizer writes result.json, report.md and evidence_map.csv; parsed Markdown, JSON, block tables and table
CSVs stay under parsed/. A partial fallback is saved before model-authored answers.

## Contracts

The canonical fields are case_id, status, result, claims and uncertainties. The exported status follows a
recognized case enum; internal_status records answered/partial/insufficient_evidence/input_error. Supported
aliases include success/completed/ok for answered, and failed/error for input_error. Unknown enum meanings are
reported rather than guessed. Additional named evidence/result/quality fields receive corresponding records.

## Boundaries

Extraction coverage and quote location do not prove scientific correctness. Image-only tables, unreadable glyphs,
ambiguous equations, conflicts and low-confidence OCR remain explicit uncertainties. The model uses text; previews
can be inspected by the user. The parser retains page and bounding-box coordinates to permit correction.

docs/USAGE.md, docs/METHOD.md and examples/README.md document reusable formats and a synthetic example;
docs/REVISION.md is the change log. `/skills/weekly-skill` in the commands is the installed skill folder; use the
path of this folder instead when the skill is installed elsewhere. `scripts/docparse.py` also runs as a standalone
parser, and `scripts/selftest.py` checks an installation on a generated PDF.
