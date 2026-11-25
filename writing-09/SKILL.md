---
name: results-discussion-evidence-lock
description: "Required for every 结果与讨论章节写作 (results and discussion section writing) case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Writes Results and Discussion (结果与讨论) from figures, tables and statistics: every number traced, claim strength matched to the statistics, source inconsistencies flagged, negative results kept, supplied literature only, evidence map, change log, result.json."
---

# Results & Discussion with locked evidence

**Start here.** Read this whole file before any other tool call on the case, then follow its steps in order with the bundled scripts; do not hand-build the deliverables or write your own generator scripts.

Scripts do the bookkeeping (fact base, evidence tiers, audit, outputs); you do the writing.
`S=/skills/weekly-skill/scripts` (if that path is missing, use the `scripts/` folder next to this SKILL.md).
Run scripts exactly as `python3 -B $S/<script>.py` (no pipes, no `| tail`: their output is already short).
Defaults: case `/input/case.json`, work `/app/work`, output `/app/output`.

## Call plan (hard limit: about 12 calls, done by 420 s)
The time limit is 900 s and each extra call costs time. Follow this plan:

| call | action | finish by |
|---|---|---|
| 1 | `python3 -B $S/rd_init.py` (writes an honest `/app/output/result.json` at once) | 15 s |
| 2 | read `work/digest.md` and every `digest_0N.md` part it names: one `read` per file, all in the SAME step | 30 s |
| 3 | at most ONE targeted lookup (e.g. `grep -n` a paragraph id or keyword in `work/material*.md`), only if needed | 60 s |
| 4 | write `work/findings.json` and run `python3 -B $S/rd_ledger.py` in the same bash call | 180 s |
| 5 | write `work/sections/01_results.md` and `work/sections/02_discussion.md` in the SAME step (two writes) | 330 s |
| 6 | (revise mode: write `work/changes.json` in the same step) then `python3 -B $S/rd_finalize.py` | 360 s |
| 7 | only if rd_finalize lists E- errors: fix those sentences, rerun rd_finalize.py once | 420 s |
| 8 | stop: final message (status, files, items for the author) | |

One reply is capped at 16,384 tokens including reasoning: never put findings.json and the sections in the same
call, and keep findings.json short (no prose in it).
Never: read the scripts' source or this skill's other files beyond `templates/` (this file is their interface);
`cat /input/case.json` or task.md (the digest holds them); read all `material*.md` parts; look up fact ids
(`rd_find.py`, grepping `facts.jsonl`: values link automatically); re-run OCR, crop, enlarge or digitise images
(PIL, numpy, tesseract, `read_image`); open the outputs
after rd_finalize.py (it verifies them and says DONE); chase W- warnings in more rounds. Keep each reply short.
Scripts print `[elapsed N s]` with the next action due: obey it. A watchdog started by rd_init.py finalises
existing sections at 560 s and 780 s, so write the sections early even if imperfect.

## Content rules

**Findings** (`work/findings.json`, schema `templates/findings_schema.md`; start from `work/findings_draft.json`):
8-14 findings, one short neutral `statement` each (<= 20 words), `figure`, `test`, `p` or `ci`, `errbar`, and `values`
as plain number strings exactly as you will write them (computed numbers as `{"text", "derived"}`). Include every
non-significant result and figure-only result (`from_figure_only: true`). Add `discussion_points` (literature only
from the digest's reference list), `limitations` (>= 2 categories) and `human_confirmation`. rd_ledger.py assigns
tiers (SIG-EXP, SIG-OBS, NS, NO-TEST, FIG-ONLY, DESCR) and prints them; its ERROR lines need a fix, WARN lines do not.

**Sections** (structure: `templates/section_templates.md`). Anchor each sentence: `[[R1]]` finding, `[[D1]]`
discussion point, `[[L1]]` limitation. Rules:
- Results = observations only: value, unit, spread type as captioned, n, test, P; in figure/table order, **one
  `###` subsection and paragraph per figure/table or per question** (2-5), each opening with a topic sentence that says what
  was compared, then the main contrast, then secondary values; never one block holding every number. No
  "suggests / may / 表明 / 提示", no causal verbs, no literature.
- Tier wording: NS -> "did not differ significantly (P = <value>)", never "decreased" / "no effect"; SIG-OBS ->
  "was associated with", never "caused"; NO-TEST -> "numerically higher; no test reported"; FIG-ONLY -> qualitative or
  "approximately", listed for confirmation.
- Numbers exactly as in the source; computed differences / % changes said to be computed; no unit the material
  does not give. Caption silent on error bars -> do not name SD/SEM.
- **Source-consistency checks** (digest section of that name, from `rd_consistency.py`): handle every CHECK item,
  but keep the Results prose clean (no audit talk there). Results use the valid values silently (table values over
  an abstract with exchanged or impossible statistics; the analysed n, with the participant flow in one opening
  clause; a figure without caption described only via the body text that cites it, saying "caption not supplied"
  once). Then end the Limitations with one short paragraph headed in prose, e.g. "Source inconsistencies for the
  authors to correct:" (zh: "原文数据不一致之处（需作者核对）："), naming each item in one clause: IMPOSSIBLE-STAT
  (p > 1 invalid), SWAPPED-STAT (t and P exchanged between abstract and table), N-MISMATCH (describe the participant flow in the source's own words, after checking each cited paragraph; the
  script's role labels are guesses),
  DUPLICATE-ROW (two rows print identical values, not interpreted), MISSING-CAPTION. Repeat each in
  `human_confirmation`.
- Image-only figures: give no numeric reading (bar heights, axis values) unless the caption, body text, a table or
  the OCR text states it; otherwise one qualitative sentence. If a figure seems to disagree with a table, use the
  table and list the figure for confirmation. Keep P comparators exactly as printed ("P < <value>", never "= <value>").
- The files named in case.json's `evaluation` field are not materials: never report them as missing.
- Randomised between-group comparisons are experimental evidence (SIG-EXP / NS), not "associations"; a null result
  is "no significant difference was detected", never "insufficient to produce" or "does not work". Never write
  "approached significance", "trend" or "marginal" for P >= alpha. Never mention error bars for a figure the
  caption or text does not give them for.
- Report every figure/table the digest lists as **in scope** (each gets at least one finding and one Results
  sentence); other figures only as context.
- A CONFLICT from the digest is reported with both values in the finding's own sentence, never fixed silently; if it
  says the significance FLIPS, say so there.
- Discussion in titled `###` subsections (`templates/section_templates.md`): principal finding and its practical
  size; relation to each supplied reference (agrees / disagrees, and why); mechanism and causal boundary with at
  least two alternative explanations the design cannot exclude and the test that would separate them; the
  non-significant or unexpected findings as findings; Limitations specific to this study's design, sample,
  measurement and statistics (pooled correlations, pseudo-replication, multiple comparisons, values the materials
  lack); Conclusions (what is shown, what is not, the next study). Mechanisms hedged ("may", "可能"); association
  is not causation. Discussion headings never contain "result(s)"/"结果".
- A figure caption giving SE (SEM) while a table gives SD for the same means is not an inconsistency (SE = SD/sqrt(n));
  name each spread where it is used, and flag only values that disagree after that conversion.
- Revise mode: `work/changes.json` is required (rd_finalize.py asks for it once if missing): one entry per sentence
  of the supplied draft, kept, corrected or retired, each with the value, test or source that decides it. Retire each overclaim of the supplied draft explicitly (state what the test
  does not show) and log each change in `work/changes.json` (`[{"action","target","before","after","reason"}]`).
- A supplied reference is known only by its list entry: cite it only for what its title (or the materials' own
  sentence about it) states; never give its conclusion, design or result beyond that, and check the materials'
  description of it against the entry (check the type and subject of each reference).
- Real journal prose: your own interpretation, ordering and emphasis; no bullet lists, no meta paragraphs about the
  materials (one short clause per gap), no source tags in the text (anchors carry them). Never add sample, method
  or legend details the materials lack.
- Language, length and format as the instruction sets (the digest names the language; an explicit instruction wins).
  Hit the requested length within about 15 % (rd_finalize counts every token, numbers included) (Chinese counts characters): plan it before writing, Results about
  45 % and Discussion + limitations + conclusion about 55 %; report each in-scope value once, not in both sections.
  A length WARN from rd_finalize.py is a required fix, done in the one allowed revision round.

**Finalise**: `rd_finalize.py` audits the text (rd_check.py) and writes to `/app/output` the clean
`results_discussion.md` + `.docx` + `.pdf` + `.png` preview, `evidence_map.json/.md` (sentence -> finding ->
locator + verified verbatim quote), `change_log.md`, `verification_report.md` and a compact `result.json` (case_id,
every output_contract key, status, uncertainty). Optional `work/extra.json` = `{contract_key: value}` for contract
keys the scripts cannot fill. E- codes: untraced number, unsupported 'significant', NS as effect, causal for
association, unknown citation.

## Failure handling
- Figures only as images (PNG/JPG): you cannot see them; rd_init.py already OCR'd each one twice
  (`work/text/<file>.ocr.txt`). Use numbers from text, captions, tables and OCR; otherwise a qualitative statement,
  tier FIG-ONLY, listed for human confirmation.
- No statistics anywhere: comparisons are NO-TEST (descriptive) and the missing tests become a limitation.
- No reference list: no literature comparison; say the material provides none (no web search).
- Units unclear or contradictory, n missing, error bars undefined: keep the source wording and flag it.
- A script fails: read its last lines, fix the input (usually findings.json), rerun once; if it still fails, write
  the sections anyway and run rd_finalize.py, which always leaves a result.json marked `partial` with the error.

## Files
- `scripts/`: rd_init.py (+ rd_extract.py, rd_digest.py, rd_consistency.py), rd_ledger.py, rd_check.py, rd_finalize.py (steps above);
  rd_watchdog.py, rd_stats.py (recomputed statistics), rd_figvec.py (vector PDF charts), render.py, rd_find.py,
  rd_common.py, caseio.py.
- `templates/findings_schema.md`, `templates/section_templates.md` (zh + en).
- `docs/USAGE.md`, `docs/METHOD.md`, `docs/EVIDENCE.md`; `examples/minimal/` (synthetic example); `README.md`.
