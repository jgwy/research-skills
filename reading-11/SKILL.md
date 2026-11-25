---
name: reading-benchmark-kit
description: "Required for every 文献阅读 Benchmark 与评测工具 (literature-reading benchmark draft) case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Builds judgeable reading-benchmark items from supplied text: cards with verbatim evidence, key facts and a 0/1/2 rule, a deterministic scorer, synthetic checker, a real scored baseline run with auto-vs-review agreement, failure library and versioned snapshots."
---

# Reading benchmark kit (reading-benchmark-kit 1.7.1)

**Start here.** Read this whole file before any other tool call on the case, then follow its steps in order with the bundled scripts; do not hand-build the deliverables or write your own generator scripts.

Turns a benchmark-draft workorder (usually four items) over supplied paragraph/table text into an item set that
other people can score the same way: every item has a reference answer tied to verbatim evidence, machine-checkable
key facts, a 0/1/2 rule, and a scripted check that the rule gives the reference full marks and wrong answers less.
Everything is standard-library Python; no network, no extra model calls.

## Run recipe (target <= 22 model requests, <= 520 s)

Rules for the whole run: no subagents, no web search, no `read_image`; never write inside the skill folder; keep each
reply short (no reply over ~6k tokens; write files with a tool call, not in chat). SK=`/skills/weekly-skill`.
**Do not read the kit's scripts or docs and do not write your own parsers for material.json**: this file describes
every rule, and `bk_show.py` already prints the material verbatim (measured: reading the sources cost ~4 min of the
900 s). Aim to write cards.json by request 12 and finish by request 22.

1. **Prepare (1 call).** `python3 /skills/weekly-skill/scripts/bk_prepare.py --input /input --work /app/work --out /app/output`
   It indexes every material file (any JSON schema with id + text fields; .txt/.md; PDF via pdftotext), finds the
   workorder (structured list in case.json or another input file, else numbered prose in the instruction), lists
   dangling paragraph ids, writes `/app/work/{case_meta.json, material_index.json, outline.txt, cards.template.json}`
   and a valid draft `/app/output/result.json` (status partial) at once. Read its summary. Also `cat /input/case.json`
   if the summary shows extra requirements (do not re-read task.md; it is in your instruction).
2. **Read the sources (2-5 calls).** `python3 $SK/scripts/bk_show.py X01-P012 X01-P007 ...` prints paragraphs verbatim
   (short ids like `P012` work; HTML tables are shown as `| cell | cell |` rows, which may be quoted as shown); `python3 $SK/scripts/bk_show.py --grep 'regex'` finds where a fact (or its absence)
   is stated. `head -c 3500 /app/work/outline.txt` gives the id list. Read only what the items need.
3. **Write `/app/work/cards.json` in ONE write, compact** (no `scoring_rule` - it is generated; one-line
   `difficulty_reason`; at most 3 evidence quotes per item; whole file under ~7,000 characters). Decide all four
   items first, then write; do not draft cards in your reply text (shape of `cards.template.json`; one card per workorder entry, same
   order, keep the workorder's ids). Fields and rules below.
4. **Build (1 call).** `python3 $SK/scripts/bk_build.py --work /app/work --out /app/output`
   It lints every card (ids exist, quotes verbatim, key facts present in the reference and traceable to the quotes),
   snapshots version v0.N with per-card sha256, runs the technical synthetic checker (probe answers: gold,
   gold_with_context, source_quote, no_citation, partial, wrong_number, swapped_roles, distractor, false_refusal / fabricated + hedge_plus_claim, empty, overlong, malformed; scored twice
   plus once in reverse order), writes `/app/output/benchmark/` (itemset.json/.md, bk_score.py, score_sheet.csv,
   runs/<run_id>/{run_config.json, responses/*.txt, scores.jsonl}, failure_library.json, dashboard.md, versions.json,
   manifest.json, README.md, rule_comparison.json = the same probes scored by the old keyword rule, to show what the
   0/1/2 rule adds), a **real run** `runs/<case>-v0.N-extractive_baseline/` (a deterministic retrieve-and-quote
   answerer that sees only each question and its input material, scored by the same rule: real raw outputs, real
   per-item scores and failure types), `/app/output/README.md` (one-table overview) and the final
   `/app/output/result.json` with all output_contract keys.
5. **Fix loop (max 2 builds after the first; then stop whatever the result; stop at once when the build prints
   `TIME:`).** For each `ERROR` or `DEFECT` line, edit only that card in cards.json (small edit), add a
   `version_note` saying what changed and why, and re-run step 4: the kit logs v0.2 with the changed items and which
   scores stay comparable. `ADVISORY` lines (a verbatim quote of the evidence scores 0 because the source's wording binds a value to another
   fact's label) do not block the item and are logged in uncertainties: do not edit cards for them (measured: fixing them cost
   ~2 min and the review step).
   Warnings: always fix a `term ... not found in the cited paragraphs` warning (it is usually a
   misread symbol or unit, e.g. a dropped Greek letter or superscript); fix others if cheap (usually widen a quote), else leave them (they go to
   uncertainties). When it prints `REVIEW` or `DONE`, go to step 6.
6. **Review the real run (1 write + 1 build), then stop.** When the build prints `REVIEW`, read the `baseline Qn |
   answer: ..` lines it printed (auto scores are hidden until the review is merged; do not open scores files; `cat`
   a `responses/Qn.txt` only if the start is not enough). Judge each answer yourself with the card's 0/1/2 rule and
   write `/app/work/review.json` in one write:
   `{"Q1": {"score": 0, "reason": "<=25 words why"}, ...}` for every item. Score what the answer actually says; disagreements with the
   auto score are logged as scorer disputes for the next version. Do not edit cards.json in this step. Re-run step 4 once (same version; it merges the review and
   prints `DONE`). When it prints `DONE` (or `TIME:`), stop at once with a 3-line summary: do not run selftest.py,
   inspect or hand-edit result.json or the outputs (the build already verified them).

If a step crashes, the draft result.json stays valid; report the error and the takeover point (cards.json + step 4).

## Writing the cards (this decides the result)

- **One item per workorder entry**, in its order and with its intent (task type, focus, named source). If an entry
  names a paragraph id that is absent (dangling), build the item on paragraphs that exist, and say so in `notes`.
  If the case asks for more fields or a different item count, follow the case; extra card keys are kept verbatim,
  and `cards.json` may carry `task_understanding` and `extra_result` (merged into result.result).
- `task_type`: numeric_extraction | condition_extraction | claim_verification | comparison | conflict_check |
  not_reported | definition | method | other. `question` in the case language; self-contained (name the table,
  sample, condition and unit asked for); answerable from `input_material` alone; one unambiguous answer.
- `reference_answer`: short (<= 60 words), in the case language, numbers copied verbatim with unit, uncertainty and condition
  (e.g. "3.6 ± 0.4 mg/L, filtered sample, after 24 h"). No paragraph ids needed (the checker appends one).
- `key_facts` (2-4, atomic): numeric facts as `{"id":"F1","desc":..,"numeric":{"value":0.000512,"rel_tol":0.005}}`
  (use `abs_tol` = half the last reported digit for rounded values). **When a card has 2+ numeric facts, give each
  one `near`: 2-4 short label stems that stand next to its value in the reference and in any correct answer, in both
  languages (e.g. F1 `["mean", "均值"]`, F2 `["median", "中位数"]`; `["inlet", "进口"]` vs
  `["outlet", "出口"]`)**: a value counts only when the nearest label in its clause is its own, so swapped values
  score 0 (the kit warns on such cards without `near` and runs a swapped_roles probe). Keep labels in both
  languages even though only one appears in the reference: answerers may write either language. Labels are
  stems ("temp" matches "temperature"); a short last token is matched whole ("site i" does not match "site
  ii"). For table cells use the row label ("site ii", "untreated soil") and/or the column label; a label shared by
  several facts binds all of them. A value binds to (1) a label right after it, optionally after one unit token ("5 mL solvent-B", "10% accuracy"),
  else (2) the nearest label before it in the same clause. So never give a fact a label that also stands next to
  another fact's value (e.g. "buffer B" when both values sit next to "buffer B"). If the gold probe fails on a `near`
  card, the build prints `binding: F2 value 0.52 -> bound to ['F1'] via label 'buffer b' <-- WRONG`: remove that
  label or add a closer one, once. If it still fails, delete `near` from that card (the kit only warns) and finish.
  Never open the scripts. Text facts as `{"id":"F2","desc":..,"accept":
  ["XR-200 spectrometer", ...]}` with 2-4 specific variants (English and Chinese, notation variants: "5 bar"/"5bar", "μM"/"uM").
  One fact = one quantity or one named item: never put different quantities in one fact's accept list (the kit
  rejects it, since any one variant would satisfy the fact). Every fact must literally occur in the reference answer. `"core": false` for nice-to-have facts (e.g. the unit).
  Accept strings must be specific: never a bare digit or a word that any answer contains.
- `forbidden` (optional): `[{"id":"X1","desc":"outlet value given as inlet","patterns":["0.000047"]}]` for the
  typical wrong reading (swapped column, wrong condition). Patterns must be wrong-only: never a value that a correct,
  fuller answer could also mention (e.g. another column of the same table row); the gold_with_context probe
  fails if a pattern occurs in the evidence quotes. For unanswerable items add forbidden patterns for the tempting
  false claim (e.g. "tested in field conditions", "已在野外条件下验证"). Never forbid a topic word that the question itself uses
  (the kit rejects it: a correct answer restating the question would get 0). A pattern that also occurs in the input material (e.g. a value of another
  condition next to the asked one) is warned about: a correct answer quoting that context would get 0, so use a
  numeric fact with `near` labels instead. A pattern preceded by a negation in the
  same clause ("no conflict with Y", "与 Y 不冲突", "没有任何 X 数据") does not count, so forbid the claim, not its negation.
- `evidence`: `[{"paragraph_id":..,"quote":..}]`, quotes copied character-for-character from bk_show output
  (<= 30 words; table rows may be quoted as one row). Cover every number in the reference.
- **Not reported / boundary items**: set `"answerable": false`, establish the absence with 2-3 `--grep` searches,
  reference starts with "Not reported:" (or "未报告：") and states what IS reported nearby; evidence = the paragraphs
  you checked. No key facts needed (the kit adds the not-reported fact). Never invent the missing value. The scorer
  also gives 0 to "not reported" answers that add an un-negated claim (validated, was tested, 证实, 适用于, ...) or a
  number absent from the reference and cited paragraphs, unless the reference itself uses that word: phrase the
  reference with negations ("only laboratory samples were examined" is fine; avoid "it was validated for ...").
- **Verdict items** (claim_verification, conflict_check, comparison): make the verdict itself a key fact
  (`accept` ["一致", "consistent", "no conflict", "无冲突"] or the opposite) and put the opposite verdict in
  `forbidden` (["不一致", "inconsistent", "矛盾", ...]; check the gold does not contain them); bind each
  condition-specific value to its condition with `near`. Latin accept strings match on a word start, so
  "consistent" does not match "inconsistent".
- **Numbers**: prefer `numeric` facts to number strings in `accept` (numeric facts match 1.2e4, 1.20×10^4,
  1.2·10^4 alike). When the question asks for an uncertainty or a unit, make each of them a key fact.
- **Conflict / consistency items**: quote both statements; the reference says whether they agree, with both values
  and their locations; if they disagree, add an `uncertainties` entry to the card (type conflict).
- Card `uncertainties` is a list of `{"type": not_reported|conflict|needs_human_review, "description": .., "location": ..}`.
- `difficulty` easy (one span) | medium (two facts or a condition) | hard (cross-paragraph, conflict or absence), with
  `difficulty_reason`. `data_license` defaults to the case's license; override only if the case says otherwise.
- Status is computed: `answered` only if every workorder item has a lint-clean card with full rule agreement;
  `partial` otherwise; `input_error` / `insufficient_evidence` if the material is missing or empty. Never claim more.

## Exception handling

| situation | what the kit does | what you do |
|---|---|---|
| case.json unreadable / no material | draft result `input_error` / `insufficient_evidence` | report; stop |
| material JSON with other keys, txt or PDF | schema-agnostic indexing; PDF via pdftotext (fitz fallback) | use the ids it prints |
| workorder not found | 4 empty slots, prose fallback | derive 4 items from the instruction; say so in `notes` |
| dangling source id | listed in summary, failure library, uncertainties | rebuild the item on existing paragraphs |
| quote not verbatim | lint ERROR | re-copy from bk_show |
| reference misses its own key fact | lint ERROR + gold DEFECT | align reference and key facts |
| rule too lax (distractor / wrong answer gets 2) | DEFECT | make accept strings specific or add the other paragraph to evidence if it states the same fact |
| empty / overlong / binary answer | scored 0 / truncated at 4000 chars / format_error, flagged | nothing |
| answer to an unanswerable item with a number | 0 (fabricated) | nothing |

## Files

- `scripts/bk_prepare.py` (step 1), `scripts/bk_show.py` (verbatim paragraphs / grep), `scripts/bk_build.py` (step 4),
  `scripts/bk_score.py` (standalone 0/1/2 scorer; copied into every output), `scripts/bk_lib.py` (material + workorder
  loading), `scripts/selftest.py` (known-answer self-test incl. a deliberately lax and a strict card).
- `docs/CARD_SPEC.md` (card fields, scoring rule, result fields), `docs/METHOD.md` (method, versioning, limits).
- `examples/minimal/` synthetic input + cards.json + README (illustrative output, not a formal case result).
