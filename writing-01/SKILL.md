---
name: evidence-locked-paper-writer
description: 'Use for any academic paper writing task whose input is /input/case.json (学术论文写作 / 论文撰写 / 改写 / 修订 / 章节稿 / 摘要 / 引言 / 方法 / 结果 / 讨论 / 参考文献 / 数据可得性声明) built from supplied paper material. Read this file BEFORE doing anything else. Scripts index the material, verify every number and citation in your draft against paragraph ids, and write manuscript .md/.docx/.pdf, evidence map, change log and result.json.'
---

# Evidence-locked academic paper writer (2.0.0)

## RUN RECIPE: about 8-12 tool calls in total (hard limits: 64 requests, 900 s; aim to finish by ~400 s)

**This page is the complete interface. Do not open the skill's scripts, templates or README, do not `ls` or `cat`
/input yourself, and never inspect /app/output or previews: the scripts do all bookkeeping and checking.**

```bash
python3 -B /skills/weekly-skill/scripts/intake.py   # CALL 1. Prints the task, plan, gaps, reference list (and the
                                                    # whole material if it is small); writes result.json skeleton.
```
2. If intake printed `NEXT: cat ...`, run exactly those cat commands, all in ONE response. Nothing else to read:
   the printed digest (task, plan, gaps, references with their unit ids) plus the material is everything; do not
   query material.json, index/*.json, plan.json or the scripts yourself.
3. Think briefly (a 5-10 line plan: which source paragraphs go where, conflicts to flag). Do not compose the paper
   in your reasoning. Then ONE response with two `write` calls:
   `/app/work/notes.md` (CONFLICT/GAP/CONFIRM lines) and `/app/work/draft/01_draft.md` (the whole draft).
   Drafts over ~2500 汉字 / 1500 words: split into `01_*.md` and `02_*.md` written in two responses (a response over
   16k tokens, thinking included, is cut off and ends the run). Aim at ~80% of the plan's length target.
4. `python3 -B /skills/weekly-skill/scripts/build.py` (checks, writes every deliverable and result.json; its last
   line tells you what to do).
5. Only if build says `ONE fix round`: fix every listed error and the length in ONE response (one python edit
   script over the draft files, or whole-file rewrites), then run build.py once more. Then stop: a 2-3 line final
   message. Never a second fix round; never patch one sentence per call; W-* warnings need no action.

If an error looks wrong, add `CONFLICT: checker says … but …` to notes.md instead of debugging. Each bash call is
killed after ~60 s; if build.py is cut off, rerun it with `W01_NO_PREVIEW=1` (result.json already exists).

## Draft syntax (files in /app/work/draft/, concatenated in name order)
- `# Title` once, then `## Section` titles from the plan (language of the manuscript), `### Subsection` if useful.
- End each factual sentence with its source unit id(s) exactly as printed in the material: `... 28.7 MPa {{X-P042}}。`
  or `{{X-P042, X-P043}}`. The checker auto-corrects an anchor when the number sits in another unit, so do not fuss
  over which of two neighbouring paragraphs to cite; but every number must exist in the material.
- Derived number: `... 2.1 times {{calc: 60.1/28.7 = 2.1 | X-P043}}` (operands in the listed units).
- Interpretation without new numbers: `{{inference}}`; requirement from the task: `{{task}}`.
- Missing material: `{{gap: author list not in material}}` -> rendered `【待补充：…】` / `[TO CONFIRM: …]` and listed
  for human confirmation.
- Citations: `[@R12]` or `[@R3; @R7]`, ids from intake's reference list only (n = the source's own number, so the
  source numbering is kept). Cite Rn where the anchored source paragraph cites [n]; when the material has only an
  abstract, a sentence about a cited work may say only what that reference's title says, anchored to its unit.
  Never type a reference or DOI by hand; build.py writes the reference list from the material. Do not cite R0
  (the source paper itself) in a section of that same paper.
- Figures/tables: caption paragraphs start `图1` / `Fig 1.` / `Figure 1.` / `表1` / `Table 1.` and are anchored to
  the caption unit; a table caption is followed by the markdown table (values verbatim). Optional image line
  `![图4](artifacts/fig4.png)` (path relative to /input). The model cannot view images: intake gives OCR text as
  a `*-ocr` unit; describe figures from captions and text only.
- notes.md lines: `CONFLICT: …`, `GAP: …`, `CONFIRM: …` (questions for the author), `DECISION: …`,
  `CHANGE: <old> -> <new> because … {{unit}}` (revise mode). The change log and result.json are built from them.

## Writing rules
- **You are the author.** Fluent journal prose in your own words, synthesised across paragraphs, explaining what
  results mean; not source sentences pasted in a row. Keep the scope the task asks for (one section = one section).
  Explanations come from the material too: no added rationale (why a design was chosen, what a procedure "ensures" or
  "allows") and no mechanism the source does not state; transitions may link facts, not add claims.
- **Read critically before writing.** Compare text with tables, captions, abstract and any author notes: values,
  n, P values vs "significant", swapped t/p, ratios vs words ("twice as high"), "all/均" claims, garbled
  cells, figure numbers. Supplied notes or drafts are NOT evidence when they contradict the paper: use the paper's
  value, and for each conflict write a `CONFLICT:` line plus one short visible note at the point of use.
- **Facts only from material.** No number, statistic, instrument, author, journal, year, DOI, ethics or funding
  that is not in a unit; `{{gap}}` for what is missing. Numbers exactly as in the source (decimals, unit, ±, n).
- **Claim strength = source strength.** Keep "significant"/"not significant", "may", "suggest"; no causal or
  "first/novel" claims the source does not make.
- **Complete.** Every planned section with substance; keep the source's Fig/Table numbers; every figure/table you
  cite gets a caption (translated, numbering kept) placed right after the paragraph that first cites it. Results
  sections cover the key findings of every relevant results paragraph (build prints `coverage:` if one is unused).
- **Language.** As the task says. Chinese prose gives the English term at first use: 扫描电子显微镜（scanning
  electron microscopy, SEM）; define acronyms at first use.
- **Revise mode** (intake says an original draft exists): revise the author's sentences in place, keep correct
  wording and structure, one `CHANGE:` line per edit.
- **CONFIRM lines** are substantive questions for the author (at least 3 when the material has conflicts or gaps);
  never list tool limitations or checker warnings there.

## Errors build.py may print (fix all of them in the single fix round)
| code | fix |
|---|---|
| E-NUM-UNSOURCED | number in no material unit: delete it, use the source value, or write it as `{{calc}}` |
| E-ANCHOR-ID / E-CITE-ID / E-DOI | use only ids printed by intake; never invent |
| E-SECTION | add the missing section (or a `{{gap}}` sentence saying why it cannot be written) |
| E-TABLE / E-CAPTION | add the table rows / the caption from the material, or `{{gap: … not in material}}` |
| E-UNIT / E-CALC | keep the source unit / correct the formula or result |
| E-PLACEHOLDER | replace TODO/XXX with content or `{{gap}}` |

## Exceptions (state them, never hide them)
- No material.json: intake indexes PDF/DOCX/XML/CSV/TXT/XLSX directly; a PDF without text layer is a gap.
- Missing captions, images, reference list or statistics; figure/text conflicts: intake lists those it detects
  under "Detected gaps"; copy the relevant ones into notes.md and mark them `{{gap}}` at the point of use.
- Output contract with other keys: build maps known ones; put others in `/app/work/result_extra.json`
  `{key: value}` before build.py.
- Out of time: run build.py with what exists; result.json says `partial` and lists what is missing.

Outputs (in /app/output): manuscript.md/.docx/.pdf + preview PNG, manuscript_annotated.md (anchors kept),
evidence_map.csv/json, preserved_facts.json, change_log.md/json, check_summary.json, result.json (compact, every
contract key + case_id, status in_progress/partial/completed/completed_with_open_items). For people: `README.md`, `references/method.md`,
`VALIDATION.md`, `tests/selftest.sh`.
