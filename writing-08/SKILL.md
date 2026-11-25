---
name: methods-experiments-traceable
description: "Required for every 方法与实验 (methods and experiments writing) case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Write or revise the Methods and Experiments section (方法与实验章节) of a paper from scattered materials in /input/case.json: paper text, configs, logs, code, notes, drafts. Extracts steps, setup, parameters, datasets/splits, controls and reproducibility items with file:line or paragraph sources, aligns configs vs logs vs text, flags conflicts and gaps as author questions, never invents values. Use for any 方法/实验设置/参数表/复现 writing case."
---

# Methods & Experiments chapter with traceable elements

**Start here.** Read this whole file before any other tool call on the case, then follow its steps in order with the bundled scripts; do not hand-build the deliverables or write your own generator scripts.

Pipeline: **extract -> align -> ledger -> write -> audit**. Scripts do the bookkeeping (sources, cross-checks,
tables, audit, outputs); you decide what the elements are and write the prose.
`S=/skills/weekly-skill/scripts` (if missing, use the `scripts/` folder next to this file). Run scripts exactly as
`python3 -B $S/<script>.py` (defaults: case `/input/case.json`, work `/app/work`, output `/app/output`; no pipes).

## Call plan (about 9 calls, finished by about 420 s; hard limit 900 s)

| call | action | done by |
|---|---|---|
| 1 | `python3 -B $S/me_init.py` (writes an honest placeholder `/app/output/result.json` at once) | 15 s |
| 2 | read `work/digest.md` and every `digest_0N.md` it names: one read per file, all in the SAME step | 40 s |
| 3 | optional: ONE targeted `grep -n 'keyword' /app/work/material.md` if something is unclear | 70 s |
| 4 | write `/app/work/elements.json` (schema `templates/elements_schema.md`; at most about 9,000 characters: short fields, ids and locators, no quotes), then `python3 -B $S/me_ledger.py` in the same step | 180 s |
| 5 | only if me_ledger prints E- lines: fix those entries, rerun me_ledger.py | 240 s |
| 6 | write ALL section files `work/sections/01_*.md ... 0N_*.md` in ONE step (several writes in one reply) | 360 s |
| 7 | `python3 -B $S/me_finalize.py` | 380 s |
| 8 | only if it lists items to fix: edit just those, rerun me_finalize.py once | 430 s |
| 9 | stop: short final message (status, files, the author questions) | |

One reply is capped at 16,384 tokens including reasoning: never write elements.json and the sections in the same
reply. Never read the scripts' source (no cat/sed/grep on `/skills/.../scripts`; `templates/` may be read): every script
message says what to change.
Do not `cat` case.json/task.md (the digest has them) or the whole `material.md`; do not reopen outputs after
me_finalize.py says DONE. Scripts print `[elapsed N s]` with the next action due: obey it.
A watchdog finalises at 600 s and 790 s whatever exists, so write the sections early even if imperfect.

## The element ledger (`work/elements.json`)

The digest gives you: every supplied config/log/code/notes file with line numbers, the method paragraphs with ids,
the cross-source CONFLICTS (config vs log vs notes vs paper), and a coverage scan of the six elements with the
items the materials do not report. Turn them into the ledger:
- **steps**: ordered, one operation each, with `input`, `action`, `output`, `check` (decision / acceptance
  condition). Split compound sentences of the material into separate steps; never merge several operations.
- **setup**: hardware, software + versions, environment, random seeds, repetitions, run order; training,
  validation and test (or calibration / measurement / analysis) flows kept separate.
- **parameters**: every value the materials give, with `unit`, `applies_to` (which model / arm / step / sub-task)
  and `src`. When `elements_draft.json` already holds many config/log rows, do not retype them: use the short form
  `"parameters": "draft"` + `parameters_drop` / `parameters_patch` / `parameters_add` (see the schema).
- **datasets**: name, version, size, preprocessing, split (ratio / official split / random with seed) and the use
  of each subset; for trials or lab work: participants / samples, eligibility, allocation, flow (enrolled vs analysed).
- **controls**: baseline or control condition, its version, whether it ran under the same budget/conditions,
  metrics, statistics (test, aggregation over runs, significance level).
- **reproducibility**: code, data access, environment, commands/protocol, seeds; **limitations**: each a concrete
  failure scenario ("results do not transfer when ...") with its scope, from the materials.
- **questions**: one per conflict and per missing or unsure item (what to confirm, why, where it came from).
- **changes** (revise mode): every correction of the supplied draft (before, after, reason, source).

Status rules: `sourced` only when the cited source contains the value; two disagreeing sources -> `conflict`
with both values; a hint ("probably the older centrifuge") -> `author-confirm`; nothing -> `missing` with an empty value.
me_ledger.py rejects (E-) any number that is not in its cited source: fix the source or empty the value.

## Writing the sections (`work/sections/*.md`)

Use the outline in `templates/section_outline.md` (en + zh). Six elements must each have a heading: design and
procedure steps; data/participants and splits; experimental setup; parameters; controls, metrics and statistics;
reproducibility and limitations. Place table placeholders on their own lines where the tables belong:
`{{DATASET_TABLE}}`, `{{STEPS_TABLE}}`, `{{PARAM_TABLE}}`, `{{CONTROL_TABLE}}`, `{{REPRO_CHECKLIST}}`, `{{QUESTIONS}}`
(me_finalize.py fills them from the ledger, so tables and text cannot drift; do not retype the tables).
- Anchor each sentence that carries a fact: `[[S2]]`, `[[P5]]`, `[[D1]]`, `[[C1]]`, `[[R3]]`, `[[L2]]`, or a
  locator `[[C01-P009]]` / `[[settings.yaml:L7]]`. Anchors are removed from the clean text and become the
  evidence map.
- Values exactly as in the sources (same digits and units). A conflicting value is written with both values and
  marked; a missing item is written as a marked gap, never filled: zh `[待作者确认：…]`, en `[to be confirmed: …]`
  (single brackets; double brackets are only for anchors).
- Procedure: one short narrative paragraph (order of the stages, which data each uses) followed by `{{STEPS_TABLE}}`
  (input / operation / output / check per step, generated from the ledger); do not retype the steps as a list.
  Keep training, validation and test (or measurement and analysis) conditions apart.
- Prose in the requested language, journal register, past tense for what was done; no bullet dumps outside the
  procedure list; no meta talk about "the materials" beyond one short clause per gap. Hit the requested length
  (prose only; tables do not count): me_ledger.py prints the budget; overshooting costs a rewrite.
- Revise mode: keep the author's intent and correct every draft value the materials contradict (log it in `changes`).

**Finalise**: me_finalize.py assembles, fills the tables, audits (every number traced; units; six elements
present; confirmation marks) and writes `/app/output`: `methods_experiments.md/.docx/.pdf/_preview-1.png`,
`parameter_table.csv`, `element_ledger.json`, `reproducibility_checklist.md`, `author_questions.md`,
`evidence_map.json/.md`, `change_log.md`, `verification_report.md` and `result.json`: case_id, every
output_contract key and status; the deliverable key holds the FULL chapter section by section, the evidence key holds
statement + verbatim source sentence + locator + match basis, the facts key holds every parameter with its source
sentence. Do not rewrite result.json by hand. Optional `work/extra.json` = `{contract_key: value}` for keys the script cannot map.

## Failure handling
- No configs/logs (paper text only): the ledger cites paragraph ids; the coverage gaps become questions.
- Conflicting sources: never pick one silently; status `conflict`, both values in text and table, one question.
- Missing file named in case.json, unreadable PDF, image-only data: state it in one clause, list it as a question.
- Draft numbers not supported by the materials: correct or remove them and record the change.
- A script fails: read its last lines, fix the input (usually elements.json), rerun once; me_finalize.py always
  leaves a valid result.json (status partial with the error) even if it crashes.

## Files
`scripts/`: me_init.py (+ me_params.py, me_extract.py, caseio.py), me_ledger.py, me_finalize.py (+ me_check.py,
render.py), me_watchdog.py, me_common.py. `templates/`: elements_schema.md, section_outline.md, checklists.json
(element checklist per domain profile: ML, clinical, wet lab, computational, instrument). `docs/`: USAGE.md,
METHOD.md, FAILURE_MODES.md, EVIDENCE.md (validation and limits). `examples/minimal/`: synthetic example. Version 1.1.0.
