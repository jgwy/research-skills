# Method, field dictionary and maintenance notes

Skill: `field-evidence-extractor` 1.2.0 (2026-11). Scope: one paper (organiser `material.json` with paragraph ids,
a PDF, or text/HTML/CSV/XLSX/DOCX files) + one field table (`target-fields.json`) -> one verified field table.

## The failure it targets

A base agent asked for "the value of X" tends to (1) return a number without the group, time point or comparator
it belongs to, (2) read a wide table with merged headers into the wrong column, (3) turn an approximate or
hedged statement into a firm fact, (4) answer a value that only exists in a figure with a guess, or with 0, and
(5) cite a paragraph that does not actually contain the quoted text. Every one of these is either prevented by
the workflow or detected by `fx_finalize.py`.

## Pipeline

| step | script | what it guarantees |
|---|---|---|
| index | `fx_prepare.py` | every material file becomes units with stable ids (organiser `paragraph_id` kept verbatim; PDF `p<page>-b<block>`, tables `p<page>-T<k>` cut from layout-mode text); running headers/footers dropped; pages without a text layer become explicit `pN-scan` units; a contract-complete placeholder `result.json` is written immediately |
| retrieve | `fx_prepare.py` ranking + `fx_show.py` | per field, IDF-weighted term match over all units (tables and abstract slightly preferred); excerpts are windows around the matched terms; the best table is always shown with only its matching rows |
| table binding | `fxlib.parse_table` / `column_labels` / `table_cells` | pipe, tab, HTML and multi-space tables are parsed; header rows that lack the stub cell are right-aligned; spanning header cells are forward-filled; every body cell is printed as `r<i> <row label>: [<header path>]=<cell>`, so "Run 2 / 400 nm / Absorbance" can not be confused with "Run 2 / 600 nm / Absorbance"; group rows become row-label prefixes |
| consistency scan | `fxlib.consistency_scan` (run by `fx_prepare.py`) | material-wide, model-independent conflict candidates: internal arithmetic or statistical disagreements between two statements of one fact, and broad summary claims that a later sentence qualifies; stored in `consistency.json`, shown per field, and listed in `result.consistency_checks` |
| verify | `fx_finalize.py` | quotes must be substrings of the cited unit (normalisation: whitespace, dash/minus variants, `+/-`); every number of `value` must occur in a verified quote unless the record is `derived` with a formula; status-specific requirements (below); unit present in the cited unit; hedge words in a quote of a "result"/"conclusion" record; implausible dispersion and internal date arithmetic are flagged; results without an abstract/conclusion `cross_check` are flagged; shorthand table quotes are replaced by the full verbatim source row |
| export | `fx_finalize.py` | `result.json` (contract keys + field_table + dictionary + claims + uncertainties + run_status with change log), `field_table.csv`, `field_table.md`, `extraction_audit.json` |

## Field dictionary (per-field record)

| key | meaning |
|---|---|
| field_id, field_name, requested | echoed from target-fields.json (the full original spec is kept in `requested`) |
| status | reported / not_reported / source_conflict / extraction_failed |
| status_reason | why a non-reported status was chosen (graphical only, supplement not supplied, scanned page, ...) |
| value | verbatim source string, with qualifiers and markers |
| scalar | parsed number, `{low, high}` for ranges; `dispersion`, `marker`, `qualifier` added when present |
| units | as written in the source (or `not stated`) |
| statistic | statistic type and qualifiers: mean ± SD, median (IQR), OR (95% CI), r, p, n, adjustment |
| experimental_condition | sample / group / dose / time point / setting under which the value holds |
| comparator | the baseline or other group it is compared with, with its test result |
| statement_type | measured_result, author_conclusion, limitation, speculation, method_parameter, background_or_cited, derived |
| paragraph_id, quote, location | the primary evidence: unit id, its verbatim quote, {paragraph_id, section, page, label, where} |
| evidence[] | id (paragraph_id or PDF unit), page, quote, where (table row/column path, panel), quote_check (exact / segments / fail) |
| derived | optional `{value, formula}` computed by the extractor, never presented as quoted |
| searched | for not_reported: the regexes/terms searched |
| verification | errors and warnings from the checker |

## Status rules

- reported: stated for the requested condition; >= 1 verified quote. A quote match is necessary, not sufficient:
  the row label and column path must also match the field's group, time point and unit.
- not_reported: not stated in the supplied material; `searched` lists what was searched. Absent is not zero.
  Value shown only graphically, or in a supplement that was not supplied, is not_reported with that reason.
- source_conflict: two or more places state incompatible values; all are listed with their own `value`; none is
  chosen silently. Rounding differences are not conflicts.
- extraction_failed: the value may be present but could not be read (no text layer, garbled formula, unreadable
  file, budget exhausted); a human-review location is given. Fields never answered in a run end in this status.

Overall `status`: answered (all fields have a final status, at least one reported/conflict, nothing failed),
partial (some field failed or pending), insufficient_evidence (nothing reported), input_error (no fields or no material).

## Self-check before trusting a result

1. `field_table.md`: does each condition match the column path cited in `where`?
2. `extraction_audit.json`: 0 errors; every warning either fixed or explained in `note`.
3. Re-run `fx_finalize.py` alone: it is deterministic over the answer files, so a second person gets the same table.

## Dependencies and limits

- Python 3.8+ standard library. Optional: `pdftotext` (poppler) for PDFs, else PyMuPDF (`fitz`), else pdfplumber;
  `openpyxl` for XLSX; `python-docx` for DOCX. Each is probed and the file is reported as unreadable if absent.
- The workflow assumes a text-only model: figures are read only through captions and text, never by
  looking at pixels; OCR of scanned pages is not attempted (pages are flagged instead).
- Retrieval is lexical: a field described in another language or with unusual terms needs `fx_show.py --find`
  with the paper's own vocabulary.
- Environment overrides for reuse with other paths: `FX_INPUT` (default /input), `FX_WORK` (/app/work/fx),
  `FX_OUT` (/app/output).

## Reuse on other papers

Any paper and field table in the same shape works: put `case.json` (with `case_id`), `target-fields.json`
(list of `{field_id, name/description, ...}`, or `{fields: [...]}`) and the paper files in one directory and run
the three scripts with `FX_INPUT` pointing at it. See `examples/minimal/`.
