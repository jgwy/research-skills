# 引用与事实核验 (citation and fact verification): usage and method

Citation and fact verification: citation ledger (citing sentence -> reference entry -> supported / partial / not supported / undeterminable), marker-reference resolution, source reliability, number and statistics consistency, page/paragraph/sentence locators, severity and revision.

Scope: Whether citations support the statements they are attached to, whether factual statements are sourced reliably, and whether every conclusion can be traced to a located piece of evidence.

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
Dependencies: Python 3.9+ standard library. Optional: `pdftotext`/`pdftoppm` (poppler), `tesseract`, PyMuPDF,
pypdf, python-docx; each is probed and skipped when absent (the limitation is recorded in the result).

## Output (`/app/output`)

| file | content |
|---|---|
| `result.json` | `case_id`, `status`, and every `output_contract` key: review report (findings), evidence and boundaries (manuscript version + sha256, quotes per finding, error / insufficient-evidence / norm / suggestion split, pending review), result status (pass / issue / needs_review / not_applicable / not_checked per checklist item), uncertainties, run record |
| `review_report.md` | human-readable report, most severe first, then the checklist and the limits |
| `findings.csv`, `checklist.csv` | one row per finding / check item, for sorting and hand-off |
| `review_checks.json` | validation log: quote checks, absence greps, auto-corrections, warnings |

The citation ledger appears in the structured evidence and as `citation_ledger.csv`. Each row gives the claim, reference marker, bibliographic entry, support judgment, supplied source, edition, paragraph, quotation and reason. A matched excerpt confirms that the words occur at that location. Assess the strength of support separately.

## Method in one paragraph

Every paragraph gets a stable id (organizer ids kept; PDFs `<SRC>-p<page>-<block>`), every sentence a number. A
deterministic scan lists candidates per facet (structure, declarations, numbers, statistics, citations, logic,
figures/tables, terms, privacy). The agent reads the whole manuscript and records typed findings and a status for
every checklist item. `finalize.py` accepts a finding only with a verbatim quote at a real location (it moves the
id when the quote sits in another paragraph and rejects quotes it cannot find), greps the `absent_terms` of every
"missing X" finding and flags the finding for review when X is present, normalises nature and severity, marks
unjudged checklist items `not_checked` (status stays `partial`), and writes every contract key.

## Worked example with two editions

Run [the Cedar example](examples/minimal/EXAMPLE.md) from the skill root. The signed offset changed between two editions that reuse the same paragraph numbers. The ledger follows the corrected sign through the calculation and separates a dry-weather observation from an unresolved seasonal claim.

For a supplied source, include a `cited_passage` object inside the relevant ledger row. Use the source ID printed by `ingest.py`, the original paragraph ID and a contiguous excerpt including signs, units and qualifiers. Read a selected edition with `python3 scripts/show.py --read --source SOURCE_ID`. For an unavailable work, explain what passage would settle the question and leave the object out. See [the reusable citation rules](references/review_rules.md).

## Limits

- Figures are not viewed (text-only model); cited works not supplied are not read; nothing is looked up online
  (retractions, journal policies). These limits are written into every result.
- The scan is a pointer generator with false positives; it never reports a finding on its own.
- Not for: language polishing, translation, plagiarism checks, typesetting, re-analysis of raw data, editorial
  decisions.

Maintenance: kit version in `run_record.kit`; checklist and severity anchors in `profile.json` and
`references/review_rules.md`.
