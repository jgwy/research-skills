# 研究方法与统计审查 (research methods and statistics review): usage and method

Methods and statistics review over five facets (design, variables, statistical methods, sample size/power, results reporting): located verbatim findings typed method_flaw vs reporting_gap, severity with basis, concrete revisions, deterministic statistics scan.

Scope: Research design, variable definitions, statistical methods, sample size and results reporting.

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
python3 /skills/weekly-skill/scripts/stats.py t2 M1 SD1 N1 M2 SD2 N2 --label "..." --reported "..."  # logged recomputation (R1, R2, ...)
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

Ledger for this task: (none for this task).

## Recomputation (`scripts/stats.py`, stdlib)

Student/Welch t, Cohen's d and CIs from summary statistics (`t2`), paired t (`paired`, `prepost` with an assumed
pre-post correlation), p implied by a reported t / z / chi2 / F (`p`), contingency-table chi2 with expected counts
(`chi2`), CI symmetry and implied p (`ci`, `--log` for ratios), k/n, sums, date spans, achieved power and n per
group (`power`, `n`). Each call is appended to `/app/work/recompute.jsonl` with its label and the paper's reported
values; `finalize.py` copies the log into `result.json` (`recomputations`) and a report table, and findings cite
record ids. Values agree with SciPy to the printed precision (t, chi2, F tails; checked when the tool was built);
power uses the normal approximation to the noncentral t (within ~0.01 of the exact value at n >= 20 per group).

## Registers and pacing

- `scan.py` also writes a compliance register (`show.py --scan compliance`): for each declaration type, where it was
  found and which elements its sentences carry (committee / approval id / date; consent form / who / waiver; registry
  id; repository / identifier; funder role; permission / licence). `finalize.py` copies it into `result.json`
  (`compliance_register`).
- Ledger entries that cite numbered references get the reference entries (and DOI links found in them) attached.
- A batch may carry `"overrides"` (re-rate or delete an earlier finding) and a final `"summary"` (overall
  assessment). The pace line names the next sweep item (this task's facets) until the time budget is used.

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
