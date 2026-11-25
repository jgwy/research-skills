---
name: field-evidence-extractor
description: "Required for every 文献结论与数据提取 case (/input/case.json + /input/target-fields.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Extracts each requested field_id from a paper (material.json or PDF) with verbatim value, unit, statistic, condition, comparator, paragraph_id/page/table-cell quote and reported / not_reported / source_conflict / extraction_failed status, machine-checked."
---

# Field Evidence Extractor (literature conclusions and data extraction)

**Start here.** Read this whole file before any other tool call on the case, then follow its steps in order with the bundled scripts; do not hand-build the deliverables or write your own generator scripts.

Turns one paper + one field table into a checked, reusable field table. Each value keeps the condition it holds
under, its comparator, its statistic, and a quote that a second person can find in seconds. The scripts do the
indexing, table reconstruction and verification; you do the reading and the judgement.

## Hard rules for this run (budget: 64 requests, 900 s, 16k tokens per reply)

- Work alone: never spawn subagents or tasks, never use web search or fetch. Use only files under `/input`.
- Keep each reply short (well under 6k tokens). Write answers in batches; never draft the whole table in one reply.
- `/app/output/result.json` exists after step 1 and is rewritten by every `fx_finalize.py` call, so a budget cut
  still leaves a valid, honest result. Finalize after every batch.
- Scripts live in `/skills/weekly-skill/scripts/` (below: `S=/skills/weekly-skill/scripts`). Their output is
  sized under 4 KB; do not `cat` whole papers (tool output over 8 KB is cut).
- Everything you need about the scripts is in this file: do not read their source code, and do not write your own
  Python over `/app/work/fx/*.json`; use `fx_show.py` modes instead. Target: about 20-30 requests in total.

## Steps

1. **Index and placeholder** (your first tool call; it already prints the case id, fields and material, so no
   `ls`/`cat` of /input is needed first):
   `python3 $S/fx_prepare.py`
   Prints case id, material type (organiser paragraph ids, or PDF pages), tables found, and for each field the best
   candidate units. If it says fields or material are missing, read `/input/case.json` and look under `/input`
   (`ls -R /input`) and rerun with `--fields PATH`; if there really is no material, finalize as `input_error`.
   It also prints a **CONSISTENCY SCAN**: material-wide, script-detected candidates for conflicts (internal
   arithmetic or statistical disagreements between two statements of one fact, and broad summary claims that a
   later sentence qualifies).
   Each is a prompt to verify, not a verdict; `fx_show --field` repeats the ones near a field's evidence, and
   `fx_finalize` warns when a `reported` field's evidence touches one. Then either make the field
   `source_conflict` (both quotes) or add `"conflict_resolution": "<why it is not a conflict>"`. A
   conflict_resolution is only valid when the two statements are about different things (different subgroup,
   model, time point) or differ only by rounding. Two statements of one fact that cannot both be true ARE a
   source_conflict.
   Also read `task_instruction` in `/input/case.json` once: obey any case-specific scope it states.

2. **Per batch of 2-3 fields** (about 2-3 calls per batch):
   - `python3 $S/fx_show.py --field X1 X2` shows each field's spec, focused excerpts of its top candidate units
     and the matching rows of the best table, with every cell bound to its row label and full column-header path.
   - `cross-check [... summary/conclusion]` lines are abstract/conclusion sentences on the same topic. Compare
     them with the result/table evidence: if they disagree (direction, scope, value or
     threshold), the field is `source_conflict` with both quotes.
   - When the excerpt is not enough: `--id ID` (full unit), `--table ID` (whole table grid), `--page N` (PDF page in
     layout mode), `--find "regex"` (prints the whole sentence or table line around each match, ready to quote; use English
     synonyms, symbols, units, e.g.
     `--find "n ?= ?\d+|subjects|plots"`). Search abstract, results, tables, captions AND discussion: conflicts
     between them are part of the task.
   - Write the batch's answers and finalize in ONE call:
     ```bash
     cat > /app/work/fx/answers/b1.json <<'EOF'
     [ {record}, {record} ]
     EOF
     python3 $S/fx_finalize.py
     ```
     Use a new file name per batch (b1, b2, ...); to correct a field, write it again in a later file (later wins).
     Keep each batch reply compact (about 2-3k tokens): short quotes, no essays in `note`.

   Before each batch, check: does every evidence item speak about the SAME quantity, group and measure as the
   field (not a neighbouring variable)? Do two statements of one fact agree with each other? If not, that
   is a `source_conflict` (or a `derived` note when only approximate).

   - `field words absent from the whole material: ...` means some words of the field never occur in the paper.
     Usually that is just phrasing; but when the missing word names the very thing the field asks about,
     the field is `not_reported` with `reason: "the paper contains no <thing>"`, and
     a merely related value goes only into `note`.

3. **Paper-level claims** (1 call, after the fields): write `/app/work/fx/claims.json`, a list of 5-8 key claims
   of the paper, each `{"kind": "explicit_conclusion|explicit_result|limitation|speculation", "statement": "...",
   "id": "<paragraph id>", "quote": "<verbatim>", "conditions": "<sample/setting it holds for>"}`. Cover the main
   conclusion(s), at least one limitation the authors state, and any hedged interpretation (kept hedged). Then
   run `fx_finalize.py` again; claims are verified and put first in `claims`.

4. **Fix** every `ERROR` that finalize prints (wrong quote, number not in quote, missing `searched` for
   not_reported, ...). Judge each `warn`: fix it or explain in `note`. Stop when there are 0 errors.
   Problems you noticed outside the requested fields (never restate a field's own conflict or gap there; that
   belongs in the field record), such as problems in the source itself or in the field definitions, go to `/app/work/fx/notes.json` as a list of
   `{"type": "...", "detail": "...", "evidence_ids": [...]}`; finalize adds them to `uncertainties`.
   Finalize prints the seconds elapsed since step 1; past ~560 s (or ~50 requests) stop improving: fix errors only
   and end. If requests run low (around 50 used), finalize what you have: unanswered fields are reported as
   `extraction_failed` automatically, never invented.

5. **Final reply**: 3-6 lines: overall status, counts per status, the conflicts and not-reported fields, and the
   output paths. No long summary.

## Answer record (one per field_id; keys you do not need may be omitted)

```json
{"field_id": "X4", "status": "reported",
 "value": "12 kV", "unit": "kV", "statistic": null,
 "condition": "all electron micrographs",
 "comparator": null, "statement_type": "method_parameter",
 "evidence": [{"id": "S2-P107", "quote": "at an accelerating voltage of 12 kV",
               "where": "Methods, Imaging, sentence 2"}],
 "confidence": "high"}
```

- `value`: copied verbatim from the source, including qualifiers (`about N%`, `<0.001`, `6.4 (4.8–7.9)`) and
  significance markers. Never convert units, round, merge two cells, average, or 'correct' a source typo (report it verbatim and flag it). `scalar` is parsed automatically.
- `evidence[].id`: the organiser's paragraph_id when the material has one; else the PDF unit id (`p2-b6`,
  table `p3-T1`). `quote`: an exact substring of that unit, short (one clause / one table row fragment). For a
  table cell, quote `row label | cell` (e.g. `Batch C | 0.093`, or `Coupon 3 | 4.71` for a PDF layout table);
  finalize replaces this shorthand with the full verbatim source row and keeps your shorthand as `cell`. `where`: table row + column path, figure panel, or
  sentence position. The checker accepts only verbatim quotes (whitespace, dashes and minus signs normalised).
- `condition`: group, sample, dose, time point, setting under which the value holds. `comparator`: what it is
  compared with (control, baseline, other group) with the comparison statistic if given.
- `statistic`: type and qualifiers (mean ± SD / SE, median [IQR], OR (95% CI), r, p, n, adjusted for ...).
  Table footnote markers (a, b, *) must be decoded from the footnote into `statistic` or `comparator`.
- `cross_check` (required for results, conclusions and speculation): what the abstract / conclusion says about
  the same quantity: "agrees (<abstract id>)", "silent", or "disagrees: abstract says ... (<abstract id>)". "disagrees" means the
  field is a `source_conflict`, not reported. Write it only after reading the cross-check lines / abstract.
- A field that names several quantities gets all of them in
  `value`, separated by `; `, each backed by a quote; never move part of the answer into `note`.
- Qualitative fields: `value` is the shortest verbatim phrase that answers the field (e.g. "was fully
  reversible on cooling"), not a whole sentence about other variables; keep any stated number or range that
  qualifies it.
- `note` and `reason` are read by people who never see `/app/work`: do not mention internal files, scripts or
  checks there; state the fact and its location in the paper.
- Each evidence item must be about the field's own quantity (same variable, group and measure); a neighbouring
  sentence about a related variable is not evidence, even if it is on the same topic.
- `statement_type`: measured_result | author_conclusion | limitation | speculation | method_parameter |
  background_or_cited | derived.

## Status rules (the core of the task)

| status | when | required keys |
|---|---|---|
| `reported` | the material states the value for the requested condition | value, >= 1 verified quote |
| `not_reported` | the material does not state it (absent is NOT zero) | `searched` (list of regexes/terms you ran), `reason` |
| `source_conflict` | two places state incompatible values (abstract vs table, text vs table, two tables) | >= 2 evidence items, each with its own `value`; `value` = the values side by side; `reason` |
| `extraction_failed` | the value may be there but cannot be read here: scanned page without text layer, image-only data, garbled formula, unreadable file, budget | `reason` + where a human should look |

- Value shown only graphically (bars/curves, no number in text or tables): `not_reported` with
  `reason: "numeric value not stated in text/tables; shown only in Fig N"`; add any qualitative statement in `note`.
- Value said to be in a supplement that is not supplied: `not_reported`, `reason: "in Supplementary Table SN, not supplied"`.
- A value from cited prior work is `background_or_cited`, never this study's result; if the field asks for this
  study's value and only a cited one exists, it is `not_reported` (mention the cited one in `note`).
- A number rounded in one place and given exactly in another is not a conflict: report the exact one, note
  the rounding. A real disagreement (different value, n, threshold or direction) is a conflict.
- `comparator`: name the baseline AND give its stated value when the same table/sentence states it, with any
  decoded significance marker.
- A second threshold or a nuance stated elsewhere for the same quantity goes into `note` AND
  `/app/work/fx/notes.json`, with quotes.
- A value you computed (difference, percent change, sum) is never the `value` of a reported field; put it in
  `derived: {"value": ..., "formula": ...}` next to the stated value (say explicitly whether it matches the stated
  approximation or differs), or set `statement_type: derived` when the
  field explicitly asks for a computed quantity.
- Hedged wording (may, might, suggest, would, likely, possibly) stays hedged: `statement_type: speculation`, and
  the value keeps the hedge. Firm wording in the abstract that the results contradict is a `source_conflict`.
- If a field presupposes something the paper does not contain, it is `not_reported`; mention the nearest related value
  in `note`, never relabel that value as the requested one.
- Units: as written in the source; ratios, indices, r and OR are `dimensionless`; counts are `count`; only a
  physical quantity whose unit the source omits gets `not stated`.
- Suspicious source values (impossible or internally inconsistent numbers) are reported
  verbatim and flagged in `note` with `confidence: "low"`; never "correct" them.
- A quote match alone is not proof: check that the cell's row label and column path match the field's group,
  time point and unit before writing `reported`.

## Outputs (written by fx_finalize.py)

- `/app/output/result.json`: `case_id`, `status` (answered | partial | insufficient_evidence | input_error),
  `result.field_table` (one record per requested field_id with value, scalar, units, statistic,
  experimental_condition, comparator, statement_type, primary paragraph_id/quote/location, all evidence with
  page/quote check, verification; your answer files keep the short keys `unit` and `condition`), `result.summary`, `result.field_dictionary`
  (status and type definitions, extraction rules), `claims` (one per evidence item: kind, statement, evidence,
  source_id, location), `uncertainties` (not reported, conflicts, failures, hedges, review flags), `run_status`
  (state, reason, method, change log).
- `/app/output/field_table.csv` and `field_table.md` (exports for reuse and spot checks),
  `/app/output/extraction_audit.json` (every check per field).

## Exceptions

| situation | what the scripts do | what you do |
|---|---|---|
| PDF without text layer on some pages | unit `pN-scan`, warning in prepare | fields there: `extraction_failed`, reason "page N has no text layer" |
| No material / no field table | prepare notes it; result status `input_error` | check `ls -R /input`, rerun with `--fields`; else finalize |
| Table split across pages / columns | layout-mode table units per page (`pN-T1`) | cite each part; say "continued table" in `where` |
| Unit missing in the source | finalize warns | write `unit: "not stated"`; never assume dimensionless |
| Field wording ambiguous | — | choose the reading closest to the field name, state it in `note` |

More detail on the method and a minimal worked example: `docs/METHOD.md`, `examples/minimal/README.md`.
