# 引用与事实核验 (citation and fact verification): usage and method

Citation and fact verification: citation ledger (citing sentence -> reference entry -> supported / partial / not supported / undeterminable), marker-reference resolution, source reliability, number and statistics consistency, page/paragraph/sentence locators, severity and revision.

Scope: Whether citations support the statements they are attached to, whether factual statements are sourced reliably, and whether every conclusion can be traced to a located piece of evidence.

## Input

- `/input/case.json`: `case_id`, task instruction, `output_contract` (any keys), optional review items / facets /
  claims, optional `source` / `supplied_files` metadata.
- The manuscript and any other material under `/input`: PDF (text layer, OCR fallback for pages without one),
  organizer paragraph JSON (`{"paragraphs": [{"paragraph_id", "section", "kind", "text"}]}`), `.txt/.md/.tex/.html`,
  `.docx`. Optional extra sources (cited papers, journal guidelines, supplements) are indexed with a role.

## Run (as an agent skill the paths are fixed)

```
python3 /skills/weekly-skill/scripts/ingest.py      # index + skeleton result.json
python3 /skills/weekly-skill/scripts/scan.py        # deterministic candidates
python3 /skills/weekly-skill/scripts/show.py --read # read with locators (repeat with --from)
# write /app/work/findings/b1.json ... (findings + checks [+ ledger])
python3 /skills/weekly-skill/scripts/finalize.py    # validate + write deliverables (re-run after each batch)
```
Local use: set `RV_INPUT`, `RV_WORK`, `RV_OUTPUT` to your own directories.
Dependencies: Python 3.8+ standard library. Optional: `pdftotext`/`pdftoppm` (poppler), `tesseract`, PyMuPDF,
pypdf, python-docx; each is probed and skipped when absent (the limitation is recorded in the result).

## Output (`/app/output`)

| file | content |
|---|---|
| `result.json` | `case_id`, `status`, and every `output_contract` key: review report (findings), evidence and boundaries (manuscript version + sha256, quotes per finding, error / insufficient-evidence / norm / suggestion split, pending review), result status (pass / issue / needs_review / not_applicable / not_checked per checklist item), uncertainties, run record |
| `review_report.md` | human-readable report, most severe first, then the checklist and the limits |
| `findings.csv`, `checklist.csv` | one row per finding / check item, for sorting and hand-off |
| `review_checks.json` | validation log: quote checks, absence greps, auto-corrections, warnings |

Ledger for this task: citation_ledger.

## Method in one paragraph

Every paragraph gets a stable id (organizer ids kept; PDFs `<SRC>-p<page>-<block>`), every sentence a number. A
deterministic scan lists candidates per facet (structure, declarations, numbers, statistics, citations, logic,
figures/tables, terms, privacy). The agent reads the whole manuscript and records typed findings and a status for
every checklist item. `finalize.py` looks up every quote (it moves the id when the quote sits in another paragraph;
a quote it cannot find is reported as an ERROR, the finding stays as needs_review and the run as partial), greps the `absent_terms` of every
"missing X" finding and flags the finding for review when X is present, normalises nature and severity, marks
unjudged checklist items `not_checked` (status stays `partial`), and writes every contract key.

## Self-check

Run the worked example: copy `examples/minimal/{case.json,material.json}` to an input dir, run the steps with
`examples/minimal/findings_EXAMPLE.json` as `findings/b1.json`, and compare with `result_EXAMPLE.json` (EXAMPLE
output, invented manuscript). A wrong quote produces `ERROR: quote not found verbatim`; an absence finding whose
term exists produces a WARN with the location.

## Limits

- Figures are not viewed; cited works not supplied are not read; nothing is looked up online
  (retractions, journal policies). These limits are written into every result.
- The scan is a pointer generator with false positives; it never reports a finding on its own.
- Not for: language polishing, translation, plagiarism checks, typesetting, re-analysis of raw data, editorial
  decisions.

Maintenance: kit version in `run_record.kit`; checklist and severity anchors in `profile.json` and
`references/review_rules.md`.

## Version notes (kit 1.1.0)

- A finding written again with the same id in a later batch replaces the earlier version (no duplicate rows).
- A finding's `basis` (the norm or standard it rests on) is kept in `result.json` and shown as "Norm / standard".
- Ledger entries that cite numbered references get the reference entries, and DOI links found in them, attached.
