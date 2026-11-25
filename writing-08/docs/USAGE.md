# Usage: methods-experiments-traceable v1.1.0

## When to use
Writing or revising a Methods / Materials and Methods / Experimental Setup chapter (方法与实验章节、实验设置、参数表、
复现清单) from material that is scattered: paper paragraphs (material.json with paragraph ids), configuration files
(YAML/JSON/INI/TOML), training or instrument logs, code (Python, shell, notebooks), lab or author notes, CSV/XLSX
tables, DOCX/PDF drafts. Works for ML experiments, clinical trials, wet-lab protocols, simulations and instrument
measurements (domain profiles in `templates/checklists.json`). Not for Results/Discussion writing.

## Inputs
`/input/case.json` with `case_id`, `task_instruction` (language, length, scope), `output_contract`, and the files it
names (also every file found next to it). Nothing else is needed; no network access is used.

## Steps (agent)
1. `python3 -B $S/me_init.py` -> `work/digest*.md` (task, files with line numbers, conflicts, coverage gaps,
   method paragraphs) and an early `result.json`.
2. Read the digest parts in one step.
3. Write `work/elements.json` (schema `templates/elements_schema.md`), run `me_ledger.py`, fix E- lines.
4. Write `work/sections/*.md` (outline `templates/section_outline.md`) with anchors and table placeholders.
5. `python3 -B $S/me_finalize.py`; fix the listed items once if any.

## Outputs (`/app/output`)
| file | content |
|---|---|
| methods_experiments.md / .docx / .pdf / _preview-1.png | the chapter (editable Markdown + DOCX, PDF and PNG preview) |
| parameter_table.csv | id, name, value, unit, applies_to, source, status, note |
| element_ledger.json | steps, setup, parameters, datasets, controls, reproducibility, limitations, questions, changes |
| reproducibility_checklist.md, author_questions.md | the checklist and the questions for the author |
| evidence_map.json / .md | each anchored sentence and table row -> element -> source locator -> verbatim source text |
| change_log.md | actions, corrections of a supplied draft, sentence diff, conflicts, gaps, unresolved audit items |
| verification_report.md | number audit, locator verification, six-element coverage, length/language checks, rendering |
| result.json | case_id + every output_contract key + status + run_report (compact, <= 60 KB) |

## Dependencies
Python 3.8+ standard library. Optional: PyMuPDF (PDF text), pandoc / LibreOffice / xelatex (DOCX/PDF), pdftoppm
(PNG), tesseract (OCR). Every optional tool has a fallback; render.py records which route worked.

## Environment variables
`ME_CASE`, `ME_WORK`, `ME_OUT` (defaults /input/case.json, /app/work, /app/output); `ME_NO_WATCHDOG=1` to disable the
deadline watchdog; `ME_WATCHDOG_AT=600,790`; `ME_RENDER_TIMEOUT=45`.

## Self-check
`verification_report.md` must show 0 untraced numbers, all six elements PASS and verified locators; `result.json`
`status` is `complete` only when the audit has no errors and no check FAILs.

## Maintenance
Add a domain: append items (regex, value_regex, questions) and a profile trigger to `templates/checklists.json`.
Add a parameter synonym: `SYN` / `PHRASES` in `scripts/me_params.py`. Limits: see `docs/FAILURE_MODES.md`.
