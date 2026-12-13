---
name: grounded-paper-writer
description: 'Required for every 学术论文写作 case (/input/case.json): read this SKILL.md first. Academic paper writing, rewriting and revision from supplied material (论文撰写 / 改写 / 修订 / 章节稿 / 摘要 / 方法 / 结果 / 讨论 / 参考文献 / 数据可得性声明): read every material file, write the manuscript yourself, then check every sentence and number against its source with a grounding script before delivering docx/md, evidence map, change log and result.json.'
---

# Grounded academic paper writing (3.1.0)

Start with the scientific contrast. Write the clearest account the materials support and place the evidence map beside it. Keep the source in control of each claim, including which observation a number describes and what inference its comparison permits.

Hard limits of the run: 64 model requests, 900 s, 16k tokens per response (thinking included). No subagents, no web
search. Write a contract-complete `/app/output/result.json` as soon as the first draft exists, then improve it.
Plan to deliver by ~600 s (check `date` against your start): past that, finish the current step and deliver.

## Workflow

1. **Read the task and all material.** `python3 -B /skills/weekly-skill/scripts/read_material.py` prints the task,
   detected gaps, the reference list and every material unit with an id such as `[M-P012]` (PDF text, DOCX
   paragraphs, CSV rows, BibTeX/RIS entries with missing fields flagged, OCR text of images). If it says the
   material continues in parts, read those files too. Read anything it could not index yourself. The ids are
   your source locations for the evidence map.
2. **Resolve the scientific question before writing** (one python call): recompute what the material lets you recompute and compare it with
   what the material says: ratios and % changes stated in words, totals and n-weighted means vs reported means,
   abstract vs table vs text, "N-parameter"/"N groups" vs the items listed, every CI vs the significance wording,
   "all/each/only" statements vs the table rows, author notes or drafts vs the data. Each mismatch is a conflict to
   resolve in favour of the primary data and to record.
   For a comparison, establish the independent unit, repeated readings per unit, denominator at each endpoint, direction of the contrast, actual estimate, uncertainty and decision rule. Distinguish an unadjusted interval from a decision that uses multiplicity control. A within-group change does not establish a difference between groups. Give the most important effect and its comparator before secondary exceptions, and explain the one limitation that changes how a reader should use the result. Put quantities only in passages where they advance that account. Vary the sentence structure if several findings share a design.
3. **Write the manuscript** to `/app/output/manuscript.md` (or the requested name): the sections, language, length and citation style the
   task asks for; tables with values verbatim; figure/table numbers and captions kept; the reference list built
   only from the material. Revise mode (the task supplies a draft): keep the author's headings, heading levels,
   paragraph order and correct wording; change only what the material requires.
4. **Ground it:** `python3 -B /skills/weekly-skill/scripts/ground.py /app/output/manuscript.md`, then read
   `/app/work/grounding_sheet.md`. Each flagged sentence is printed beside its best-matching source text with the
   reason: a number found in no material, a derived number (its formula is shown: check it), or scope/causal/
   rationale words the source does not use. Fix or delete every sentence the source does not support. Then
   read `/app/work/row_evidence.csv` for label-resolved sources, suspect cells and derived quantities. A global numeric match alone never verifies a group, sign or P comparator. Correct mapping or explain actual derivations in the evidence map. When reporting multiple endpoints, bind each estimate to its endpoint and group. Recover a physical source row whenever possible. Run ground.py once more after corrections.
   For CSV/TSV data the same command compares identifiable rows, explicit numerical cells, inequality signs, missing values and nominal versus adjusted P fields. It reports multi-row comparisons as ambiguous. Use the original table to adjudicate a transformed unit, a derived value or any unresolved group before calling it verified.
5. **Give authors two usable surfaces.** Write scientific facts and material limits as ordinary sentences in the paper. Put editorial questions, record conflicts, version choices and review tasks in the change log. A source stating that a decision is pending supplies a complete declaration. Do not append a bracketed query to that statement. Use an inline placeholder only where explicitly required, or when a required field genuinely has no supplied answer and the format calls for a marker.
   If your working draft already has trailing author notes, first save it in `/app/work/draft.md` and run:
   `python3 /skills/weekly-skill/scripts/author_queries.py /app/work/draft.md /app/output/manuscript.md /app/output/change_log.md`
   Use a fresh output filename. The tool preserves unresolved in-sentence gaps and skips quoted passages, tables, references and fenced code. Inspect every unresolved location. Export other formats from the resulting reading copy.
6. **Deliver** in `/app/output/`:
   - Use the case-specified editable files and names. When the user wants both, deliver `manuscript.md` and `manuscript.docx` (`pandoc manuscript.md -o manuscript.docx`; for a revised DOCX you may
     instead edit a copy of the original with `scripts/word_delivery.py`, see below) and, if quick, a PDF preview;
   - `evidence_map.csv`: claim, source file, unit id/location, quoted source text, status (verified / derived with
     formula / gap). Start from `/app/work/grounding_map.csv`;
   - `change_log.md`: actions, conflicts found and how they were resolved, material gaps, any decisions that genuinely need
     author confirmation, unresolved items;
   - `result.json`: `case_id` verbatim, every key of the case's `output_contract` (deliverable, preserved_facts,
     evidence_map, change_log, ...) with real content or file pointers, `status` (completed / completed_with_open_items
     / partial) and its limits. Check it: `python3 -B /skills/weekly-skill/scripts/check_result.py`.

## Writing rules

- **The material is your only witness.** Every sentence must be something the material states. No added
  rationale (why a design was chosen, what a model "accounts for"), no design detail nobody reported (a per-group
  analysis, a balanced schedule), no mechanism, no only/all/lowest comparison you have not checked row by row.
- **Claim strength = source strength.** Keep "associated", "may", "suggest", "not significant"; a non-significant
  difference is not a trend, a plateau or a saturation; no causal or "first/novel" claims the source does not make.
- **Never pad to reach the length range.** If the material is thin, write a shorter faithful text and say so in the
  change log. A missing sentence costs less than an invented one.
- **Numbers exactly as in the source** (decimals, unit, ±, n, P). A derived number must be recomputable from the
  cited values; give the formula in the evidence map.
- **Conflicts:** supplied notes or drafts are not evidence when they contradict the data. Prefer the version explicitly designated authoritative. Record the disagreement in the change log, including each competing location. Only mark an unresolved gap inline where the requested genre allows it.
- **References:** only entries from the material. Never complete a missing author, year, volume, pages or DOI;
  mark the entry in the reference list itself as incomplete. A citation must support its sentence; a reference
  known only by its title supports only what its title says.
- **Declarations:** quote the actual release decision or state the information is unavailable. Put the request to the responsible author in the change log. Keep separately supplied public links and data permissions distinct.
- **Language:** as the task says. Chinese prose gives the English term at first use: 扫描电子显微镜（scanning
  electron microscopy, SEM）; define acronyms once.
- **Clean prose:** no unit ids, file names, verification tags or reviewer notes in the manuscript; those belong in
  the evidence map and change log. Any word count you report is measured on the prose (tables, captions and
  references excluded).
- Figures: the model cannot view images. Describe figures from captions and text only; list unseen figures for
  human confirmation.

## Revised Word files (optional)

`python3 scripts/word_map.py original.docx --out map.json` lists paragraphs (with table cells and comments);
`python3 scripts/word_delivery.py original.docx actions.json reviewed.docx` applies exact `{id, paragraph, quote,
replacement}` actions to native Word runs, keeping styles, fields and hyperlinks. Use it when the task wants the
author's own document back with tracked-style minimal edits; otherwise pandoc output of the revised markdown is fine
(keep the author's heading levels).

## Exceptions

- PDF without a text layer, unreadable file, missing captions/images/references/statistics: say so in the change
  log and in result.json; never fill the gap.
- Out of time: deliver what exists with `status: partial` and the list of what is missing.

Files: `scripts/author_queries.py`, `scripts/evidence_rows.py`, `scripts/read_material.py`, `scripts/ground.py`, `scripts/check_result.py`, `scripts/word_map.py`,
`scripts/word_delivery.py` (libraries: `intake.py`, `caseio.py`, `common.py`, `finalize.py`);
`templates/section-contracts.md` (what each section must contain); `examples/minimal/` (synthetic example, not a
test case); `tests/selftest.sh`; `README.md`; `VALIDATION.md`.
