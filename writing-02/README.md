# academic-language-polishing (Skill) — README

## 中文快速上手
用途：对论文、摘要、学位论文、基金申请书、审稿回复做学术语言润色（中文或英文；纯文本、Markdown、LaTeX、DOCX、
material.json 段落均可），逐句最小编辑，每处修改给出原文、改文、修改类型和理由；脚本保证数字、单位、引用编号、
图表指向、公式、LaTeX 命令和否定不被改动，限定强度、因果措辞、量词和统计术语的改动必须声明并交作者确认；按术语表
全文回扫并报告术语冲突。调用：`python3 scripts/prepare.py` -> 模型逐批写修改块 -> `python3 scripts/apply.py`
（检查）-> `python3 scripts/apply.py --final`（输出）。自测：`python3 tests/selftest.py`。校验范围与限制见 `docs/VALIDATION.md`。

Version 3.1.0 (2026-11-06). Licence of the
skill text and scripts: CC BY 4.0. Python 3.9+ standard library only (DOCX/PDF rendering uses pandoc, python-docx,
LibreOffice or PyMuPDF when present and falls back otherwise).

## What it does
Polishes supplied academic text (English or Chinese) with sentence-level minimal edits and makes every change
checkable: each edited sentence has original, revised, type labels, a reason, a word-level diff and a gate verdict.
Deterministic gates guarantee that numbers, units, citation markers, figure/table/equation pointers and math are
identical after polishing, that no negation is lost, and that hedges, boosters, causal wording, quantifiers and
statistical terms do not drift silently (a deliberate change must be declared and becomes a human-confirmation item).
A glossary-driven sweep reports term variants left, spelling drift and abbreviation first-use problems before and after.

## When to use / not use
Use: "润色", "language editing", "proofread", "improve the English", "统一术语", "去口语化", "中式英语", polishing a
translated text. Do not use for summarizing, answering questions about a paper or writing new content.

## Pipeline
| step | who | file |
|---|---|---|
| 1 intake, scope, segmentation, lint, glossary, early result.json | script | `scripts/prepare.py` |
| 2 sentence edits in the `@@ id / NEW / TYPE / WHY / FLAG` format, one batch at a time | the agent (LLM) | `/app/work/pl/edits_<k>.md` |
| 3 apply + gates + verdict (FIX or CLEAN) | script | `scripts/apply.py` |
| 4 one fix round for gate failures | the agent | `/app/work/pl/edits_fix.md` |
| 5 final: revert residual violations, sweeps, outputs, DOCX/PDF, result.json | script | `scripts/apply.py --final` |

The editing pass and the checking pass are separated on purpose ("rewrite and review as two channels"): the model never
grades its own edits; the scripts do.

## Inputs accepted
`/input/case.json` (+ any of: `material.json` with paragraph ids, `.md/.txt/.tex/.docx` drafts, inline draft text in
case.json, a glossary file (csv/json/md, see `resources/glossary_format.md`), a style guide (`*style*`/`*guide*`)).
Paragraph ids or ranges named in the instruction set the scope (`X-P002 至 X-P006`, `P002-P006`).

## Outputs (`/app/output`)
`polished.md/.docx/.pdf` (+PNG preview), `polished_<draft name>` (a .md/.txt/.tex draft rebuilt in its own format,
untouched blocks verbatim, so LaTeX stays compilable), `revision_record.md`, `change_log.csv`, `glossary.csv`, `qa_report.json`,
`editor_notes.md`, `result.json` (case_id + every output_contract key + status + human_confirmation + qa_summary).

## Supported inputs, languages, disciplines
Languages: English and Chinese (other-language spans are left as written). Formats: material.json paragraphs, .md,
.txt, .tex, .docx, inline draft text in case.json. Genres: journal article, abstract, thesis, grant, reviewer response
(`resources/style_profiles.md`). Disciplines: any; the lexicons are field-neutral and the glossary is supplied per
project.

## File map
`SKILL.md` (agent recipe) · `scripts/` prepare, apply, plcore (gates, lint, glossary), render + cli (DOCX/PDF) ·
`resources/` lexicon.json, edit_types.md, style_profiles.md, chinglish.md, glossary_format.md · `docs/` METHOD,
VALIDATION, EXCEPTIONS · `examples/` synthetic example · `tests/` selftest.py, make_case.py (synthetic case
generator with truth file), score_polish.py (deterministic scorer: faults fixed, fault-free sentences untouched,
facts intact, glossary).

## Maintenance
Version history: 1.0.0 first release; 2.0.0 fewer agent calls, deterministic edit precedence, glossary notes, LaTeX
support, product inline in result.json; 3.0.0 input_error status, docs, case generator and scorer; 3.1.0 read-back pass (readback.md + residual-error checklist, merged fix blocks). Extend
`resources/lexicon.json` for a new field; run `tests/selftest.py` after any change.

## Self-check
`python3 tests/selftest.py` — 28 known-answer checks of the gates (incl. LaTeX commands), splitting, block parsing,
edit-file precedence and the end-to-end example. `examples/` holds a synthetic example (not a test case).

## Limits (honest)
- Gates are lexical. They catch changed numbers/citations/pointers exactly, but hedge and causality checks rely on the
  lexicon in `resources/lexicon.json`; paraphrases outside it are not detected. Extend the lexicon for your field.
- Lint hints are regex candidates (agreement, articles, spacing, colloquial and Chinglish phrases); the agent decides.
- Cross-language (translation + polishing) cases gate only numbers, citations, pointers and math per sentence.
- Sentence splitting can mis-split unusual abbreviations; edits can merge ids (`S02+S03`) to compensate.
- The quality of the wording itself still depends on the model; the skill makes its changes minimal, explained and safe.

## Reuse in your own project
Replace `/input` with a folder holding `case.json` (keys `case_id`, `task_instruction`, `output_contract`) and your
draft; run the same three commands with `--input/--work/--out`. The lexicon, glossary format, edit-type taxonomy,
register profiles and Chinglish table are plain files you can edit for your discipline.
