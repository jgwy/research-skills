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
(`chi2`), CI geometry (use `ci EST LO HI --level P --wald` for a compatible normal interval, or `--df DF` for Student intervals, `--log` for ratios), exact Holm step-down correction for a complete family (`holm ALPHA P1 P2 ...`), k/n, sums, date spans, prospective sensitivity and n per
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
  assessment). Save substantive findings early. Stop once requested coverage is complete and the export is correct.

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


## Evidence and uncertainty

Match the quoted text at the reported paragraph. When relocating a passage within a source, the checker requires a unique candidate paragraph. An ambiguous location, an unverified second quotation or a reordered ellipsis is carried into the review list. Signed values, comparator symbols and numeric unit case are significant. Use a longer fragment when several sentences quote the same words. Numbered PDF headings on distinct text lines are preserved even when there is no blank line before the body; inspect ambiguous headings and any image-only table separately.

Batch order uses the numeric sequence. Finalize after substantive edits so the exported record reflects the latest pass. The automatic check can verify the anchor or interval geometry. Interpretation of the experiment remains an editorial judgment.

### A paired measurement ledger

Use `python3 scripts/stats.py paired-rows observations.csv --unit specimen --condition visit --before initial --after final --value signal --combine mean --repeat readout --level 90 --out pairs.json` when those are the actual fields and the protocol requires one mean per specimen and visit. A repeat label must identify the same technical reading across the two conditions before requesting repeat-level matching. Omit it when only the independently paired scientific units are known. The ledger includes source lines, condition values, incomplete units, exact ties and separate measurement-level and unit-level counts. The two-sided Student interval assumes an appropriate independent-difference analysis. A contrast shared across multiple clusters or arms needs a different sampling model.

## Use one analysis set across a paired review

For a focused set of claims, return the requested evidence and verdicts in the case schema. A complete manuscript review uses the full reporting workflow. Supply the relevant protocol reference with `--label` so it travels with the recomputation record.

Example for one independent specimen per row group, three positions per instrument and a prespecified reduction in measured error

```sh
python3 scripts/stats.py paired-rows measurements.csv \
  --unit batch,specimen --condition instrument --before current --after candidate \
  --value error --replicate position --required 3 --combine median \
  --resolution 0.01 --sign lower --alpha '<0.025' --label 'Analysis plan §4' \
  --out work/contrasts.json
```

`--required` enforces complete cells before computing either condition estimate. A pair such as `3,4` specifies unequal reference and target counts. Choose `--available` only for an explicit observed-data rule. Without a declared policy, partially observed or unequal repeats require clarification. Preserve suspect duplicate keys until their provenance is resolved. The command checks replicate identity within conditions via `--replicate`. Use `--repeat` for explicitly paired technical measurements. One unit contributes at most one independent difference.

The sign test conditions on nonzero differences and uses an inclusive binomial tail at probability one half. The two-sided form doubles the smaller inclusive tail and caps it at one. A missing threshold leaves the decision open. The paired median includes zero changes. Resolution applies to estimates and differences, with midpoint ties rounded to even or, under `--rounding half-up`, away from zero. Express the threshold comparator explicitly when equality matters. For the paired Student calculation use `--level` in percent in place of the sign-test options.

The source-row record includes observed counts, eligible estimates and excluded IDs. Files with other conditions distinguish all numeric readings from those in the selected comparison. Lack of a prospective power calculation and lack of a decision threshold are separate questions. A sign test with no directional observations gives no decision.
