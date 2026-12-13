# 论文逻辑与论证审查 (manuscript logic and argument review): usage and method

Logic and argument review: claim-evidence ledger, overclaim and causal-from-association checks, reasoning gaps, cross-section coherence (aims delivered, abstract vs body, methods vs results); verbatim located findings with severity basis and sentence-level rewrites.

Scope: Claims, evidence, reasoning chains and section coherence.

## Input

- `/input/case.json`: `case_id`, task instruction, `output_contract` (any keys), optional review items / facets /
  claims, optional `source` / `supplied_files` metadata.
- The manuscript and any other material under `/input`: PDF (text layer, OCR fallback for pages without one),
  organizer paragraph JSON (`{"paragraphs": [{"paragraph_id", "section", "kind", "text"}]}`), `.txt/.md/.tex/.html`,
  `.docx`. Optional extra sources (cited papers, journal guidelines, supplements) are indexed with a role.

## Run (inside the harness; paths are fixed)

```
python3 /skills/weekly-skill/scripts/ingest.py      # index + skeleton result.json
python3 /skills/weekly-skill/scripts/scan.py        # deterministic candidates
python3 /skills/weekly-skill/scripts/show.py --read # read with locators (repeat with --from)
# write /app/work/findings/b1.json ... (findings + checks [+ ledger])
python3 /skills/weekly-skill/scripts/finalize.py    # validate + write deliverables (re-run after each batch)
```
Local use outside the harness: set `RV_INPUT`, `RV_WORK`, `RV_OUTPUT` to your own directories.
Dependencies: Python 3.8+ standard library. Optional: `pdftotext`/`pdftoppm` (poppler), `tesseract`, PyMuPDF,
pypdf, python-docx; each is probed and skipped when absent (the limitation is recorded in the result).

## Output (`/app/output`)

| file | content |
|---|---|
| `result.json` | `case_id`, `status`, and every `output_contract` key: review report (findings), evidence and boundaries (manuscript version + sha256, quotes per finding, error / insufficient-evidence / norm / suggestion split, pending review), result status (pass / issue / needs_review / not_applicable / not_checked per checklist item), uncertainties, run record |
| `review_report.md` | human-readable report, most severe first, then the checklist and the limits |
| `findings.csv`, `checklist.csv` | one row per finding / check item, for sorting and hand-off |
| `review_checks.json` | validation log: quote checks, absence greps, auto-corrections, warnings |

Ledger for this task: claim_evidence_ledger.

## Method in one paragraph

Every paragraph gets a stable id (organizer ids kept; PDFs `<SRC>-p<page>-<block>`), every sentence a number. A
deterministic scan lists candidates per facet (structure, declarations, numbers, statistics, citations, logic,
figures/tables, terms, privacy). The agent reads the whole manuscript and records typed findings and a status for
every checklist item. `finalize.py` accepts a finding only with a verbatim quote at a real location (it moves the
id when the quote sits in another paragraph and rejects quotes it cannot find), greps the `absent_terms` of every
"missing X" finding and flags the finding for review when X is present, normalises nature and severity, marks
unjudged checklist items `not_checked` (status stays `partial`), and writes every contract key.

## Self-check

Run the worked example: copy `examples/minimal/{case.json,material.json}` to an input dir, run the steps with
`examples/minimal/findings_EXAMPLE.json` as `findings/b1.json`, and compare with `result_EXAMPLE.json` (EXAMPLE
output, invented manuscript). A wrong quote produces `ERROR: quote not found verbatim`; an absence finding whose
term exists produces a WARN with the location.

## Limits

- Figures are not viewed (text-only model); cited works not supplied are not read; nothing is looked up online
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


## Evidence and uncertainty

Match the quoted text at the reported paragraph. When relocating a passage within a source, the checker requires a unique candidate paragraph. An ambiguous location, an unverified second quotation or a reordered ellipsis is carried into the review list. Signed values, comparator symbols and numeric unit case are significant. Use a longer fragment when several sentences quote the same words. Numbered PDF headings on distinct text lines are preserved even when there is no blank line before the body; inspect ambiguous headings and any image-only table separately.

Batch order uses the numeric sequence. Finalize after substantive edits so the exported record reflects the latest pass. The automatic check can verify the anchor or interval geometry. Interpretation of the experiment remains an editorial judgment.
