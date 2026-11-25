# methods-experiments-traceable

Agent Skill for writing or revising a Methods / Experimental Setup chapter (方法与实验章节) from scattered material:
paper paragraphs, configuration files, logs, code, notes, tables and drafts. Elements (steps, setup items, parameters,
datasets, controls, reproducibility items, limitations) are recorded with source locators; conflicts and missing items
are listed so that they become questions for the author instead of invented values.

## Use

With an agent: install the folder as a skill; the agent follows `SKILL.md`. By hand (Python 3.8+):

```bash
python3 -B scripts/me_init.py --case path/case.json --work W --out OUT   # inventory, conflicts, coverage, digest.md
# read W/digest*.md, write W/elements.json (templates/elements_schema.md)
python3 -B scripts/me_ledger.py --work W                                  # resolve locators, check value/size/split/version
# write W/sections/*.md (templates/section_outline.md)
python3 -B scripts/me_finalize.py --work W --out OUT                      # audit, fill tables, write the outputs
```

Input: `case.json` (`case_id`, `task_instruction`, `output_contract`, named files) and the files next to it
(material.json, YAML/JSON/INI/TOML, logs, Python/shell/notebooks, notes, CSV/XLSX, DOCX, PDF).

Output: `methods_experiments.md/.docx/.pdf` + preview PNG (rendering route depends on the installed tools), `parameter_table.csv`, `element_ledger.json`,
`reproducibility_checklist.md`, `author_questions.md`, `evidence_map.json/.md`, `change_log.md`,
`verification_report.md`, `result.json`.

## How it works

Extract with locators, align parameters across sources (agreement or CONFLICT), scan six elements for gaps, record an
element ledger, write prose with anchors, audit numbers, units and coverage. Details: `docs/METHOD.md`; options and
environment variables: `docs/USAGE.md`; situations and handling: `docs/FAILURE_MODES.md`.

## Dependencies

Python standard library. Optional with fallbacks: PyMuPDF (PDF text), pandoc / LibreOffice / xelatex (DOCX, PDF),
pdftoppm (PNG), tesseract (OCR). No network access.

## Limits

Scope matching is heuristic; prose-to-prose contradictions are not detected by script; the audit checks that numbers
occur in the sources (with exemptions), not that a procedure is right. See `docs/EVIDENCE.md` and `docs/FAILURE_MODES.md`.

## Reuse and extension

Add a domain profile or checklist item in `templates/checklists.json`; add parameter synonyms in `SYN` / `PHRASES` of
`scripts/me_params.py`; adapt headings in `templates/section_outline.md`. `examples/minimal/` is a synthetic example
with its ledger and sections.
