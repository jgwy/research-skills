# results-discussion-evidence-lock

Agent Skill for writing or revising Results, Discussion and Limitations sections (结果与讨论) from figures, tables,
statistics printouts, raw data and paper paragraphs. Numbers of the text are looked up in a located fact base (integers
0-10 and masked numbers exempt), wording is checked against an evidence tier (significant experimental, significant
observational, not significant, no test, figure only, descriptive), and the inconsistencies that the scan detects are
listed for the author.

## Use

With an agent: install the folder as a skill; the agent follows `SKILL.md`. By hand (Python 3.9+):

```bash
python3 -B scripts/rd_init.py --case path/case.json --work W --out OUT   # fact base, digest.md, early result.json
# read W/digest*.md, write W/findings.json (templates/findings_schema.md)
python3 -B scripts/rd_ledger.py --work W                                 # evidence tiers + wording guide
# write W/sections/01_results.md and 02_discussion.md (templates/section_templates.md)
python3 -B scripts/rd_finalize.py --work W --out OUT                     # audit + outputs
```

Input: `case.json` (`case_id`, `task_instruction`, `output_contract`) and the materials it names: `material.json`
paragraphs, PDF, figure captions, tables, CSV/XLSX, statistics printouts, optionally a draft and a reference list.

Output: `results_discussion.md/.docx/.pdf` + preview PNG, `evidence_map.json/.md`, `change_log.md`,
`verification_report.md`, `result.json` (every `output_contract` key).

## How it works

Fact base with locators, recomputed group statistics from raw tables, source-consistency scan, findings ledger with
tiers, anchored drafting, sentence-level audit, finalise. Details: `docs/METHOD.md`; options: `docs/USAGE.md`.

## Dependencies

Python standard library. Optional, probed and skipped when missing: PyMuPDF, pdftotext, tesseract, pandoc (+ xelatex)
or LibreOffice. No network access.

## Limits

Raster figures give OCR text only (when tesseract is installed), no bar or axis readings; number matching is by value; hedge and causal lexicons are English and Chinese only; tiers
trust the P values and design words in the findings file. See `docs/EVIDENCE.md` and `docs/USAGE.md`.

## Reuse and extension

Wording per tier: the `WORDING` table in `scripts/rd_ledger.py`; lexicons in `scripts/rd_check.py`; section structure in
`templates/section_templates.md`. `examples/minimal/` is a synthetic worked example.
