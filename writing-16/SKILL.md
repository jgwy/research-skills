---
name: research-translation-ledger
description: "Required for every 科研成果转化写作 (research translation writing) case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Rewrites a paper or report for another audience or genre (科普文章, 项目申报材料, 政策简报, 技术报告, 通俗摘要, 新闻稿, 双语): you write the piece, scripts link every sentence to its source paragraphs, audit numbers, baselines, terms and qualifiers, and write result.json, 逐段对照, .md/.docx and PDF/PNG previews."
---

# Research translation, written freely and checked afterwards

**Start here.** Read this whole file before any other tool call on the case, then follow its steps in order with the bundled scripts; do not hand-build the deliverables or write your own generator scripts. Do not spawn subagents and do not use web search.

## 0. Run recipe (about 15-25 tool calls; finish well before 700 s)

```bash
S=/skills/weekly-skill/scripts/w17.py
python3 $S init                # 1. index material, fact list, brief guess, result.json skeleton (do this first)
python3 $S read --page 1       # 2. read EVERY digest page init announces (parallel calls in one turn) and
                               #    /app/work/w17/organizer_block.txt if init names it
#   3+4. write /app/work/w17/draft.md (the finished piece, your own way, no tags) AND notes.json in ONE reply
#        (two parallel write calls); start writing right after reading, without a long plan in your head
#      notes.json: one small file, <= ~3 KB, short strings; schema below
python3 $S count               #    length vs the window, per section (never write your own counting scripts)
python3 $S build               # 5. links sentences to sources, audits, renders, writes result.json + 逐段对照
#   6. fix every ERROR and the WARNs that are real with targeted edits to draft.md, build again (max 2 more rounds)
python3 $S check               # 7. final contract check, then stop with a 3-line summary
```

notes.json schema (write summary, genre, audience_profile, genre_mapping, keep/compress/drop, conflicts, human_checks, material_gaps; the rest only when needed; use the source ids init prints):
```json
{"summary": "one or two sentences: what was rewritten for whom, what was kept, cut and flagged",
 "genre": "public_article | project_application | policy_brief | ... (one value)",
 "audience_profile": {"reader": "...", "prior_knowledge": "...", "purpose": "...", "depth_and_terms": "..."},
 "genre_mapping": [{"source_element": "Results, Table 2", "target_section": "## 结果"}],
 "keep": [{"source_ids": ["S1-P004"], "what": "main result + its control", "why": "core finding"}],
 "compress": [{"source_ids": ["S1-P010"], "what": "...", "why": "..."}],
 "drop": [{"source_ids": ["S1-P020"], "what": "...", "why": "background, no evidence lost"}],
 "term_lock": [{"source": "zinc-rich coating", "target": "富锌涂层", "first_use_gloss": "一种含大量锌粉的防锈漆"}],
 "conflicts": ["..."], "human_checks": ["..."], "material_gaps": ["..."], "edits": ["..."]}
```
`conflicts`: before writing notes, compare every headline percentage, multiplier ("x-fold") and
"improved by N%" in the abstract/discussion/conclusion with the table values it rests on; each mismatch is a
conflict, and the draft states the table value (with its control group), never the mismatched claim. Also list
every evaluative claim of the abstract/discussion that no result in the material backs ("safe",
"will reduce", a generalisation beyond the sample): each is a `conflicts` entry too, and the draft never
repeats it. Where the conflict goes: for decision readers (policy brief, project application, tech report, any
section on evidence or limits) say it in ONE plain sentence in that section ("原文摘要称
'……'，但表N的数值为……，本文按表N") and repeat it as an author question; for public articles and lay
summaries keep the text clean (state the table value only) and put the fact-check in notes.json. Every conflict
also becomes a `human_checks` item for the author. When a
table has several model columns (crude / adjusted), quote one column consistently (normally the fully adjusted
one) and name it once.
(`keep/compress/drop`: 4-10 rows in total, grouped; `brief: {"length": {"min","max","unit"}, "length_assumption"}`
only to override init's length guess; `derived_numbers: [{"value","how","from"}]` for numbers you computed.)

How the check works: `build` attaches source paragraph ids to each sentence of `draft.md` by its matching numbers only, then audits the text against those paragraphs. Sentences without numbers are not linked
automatically: for the few that state a finding, a limitation or a mechanism, add the source id yourself at the end
(`...尚未做户外试验。[[S1-P004]]`); it is kept as written and shown in the 逐段对照.

Rules that apply throughout:
- Budget: aim for 15-30 requests and under ~500 s (hard caps 64 requests, 900 s). Each `build` prints
  `TIME ... s`; when it says STOP, stop. Every reply is one request: put independent edits in ONE reply as
  parallel edit calls (5 edits = 1 request, not 5), and make at most ~12 edits over the whole run.
- Editing files: the write tool refuses to overwrite a file you have not read in this session. Change draft.md
  with the edit tool (targeted string replacements), or read it before rewriting it whole. Never write ad-hoc
  Python to count, search or patch the draft: `count`, `build` and the edit tool cover it.
- Use ONLY the supplied material. No web, no memory of the paper, no outside numbers or facts, also not in glosses
  and analogies (no brands, products that use it, history). If the brief needs something the material lacks, say so
  in the text where this reader would expect it (only gaps that matter for the reader's question; no stock
  sentences about data the topic does not need) and list it in `notes.json.material_gaps`.
- Definitions and glosses come from the material itself or are neutral (a unit name, "a statistical method that
  ..."); never add outside facts to explain a term.
- Time is limited (hard cap 900 s). Write the draft once, aim at the middle of
  the length window (the maximum is a hard limit: run `count` before the first build), then only targeted edits.
  First drafts tend to overshoot: write to the LENGTH TARGET that `init` prints (about half-way into the window,
  e.g. 600 for 500-700); budget each section before writing. If `count` says TOO_LONG, cut whole sentences of
  background in one reply (parallel edits), not word by word. Do not read the skill's scripts. Do not open
  PNG/PDF previews; `check` reports whether they exist.
- `result.json` exists from step 1 on; `build` overwrites it. If time runs short, run `build` on whatever draft you
  have: a partial, honest result beats none.
- Write in the language of the instruction. For drafts over ~2500 汉字 / 1500 words, write draft.md in 2-3 parts.
- `show --ids S1-P040..S1-P045` prints full paragraphs; `show --kinds table` prints all tables.

## 1. Write the piece

Read the brief (task_instruction, organizer block) and pick the genre card in
`/skills/weekly-skill/references/genres.md` (read only that card). Organizer section titles are enforced from the
case: use them verbatim as `##` headings. Then write as a skilled science writer would for this reader: hook on the
reader's actual question, tell what was studied, found and not found, explain every term the reader would stumble
on (replace variable codes by plain words), keep the prose flowing. Coverage: every variable, group or
test you introduce gets its result, and every finding in the source's abstract/conclusion appears.

What matters most:
1. Every number belongs to the right object, group, material and condition, exactly as in the source. Keep the
   comparison baseline in the same sentence. A percentage in the prose may use another baseline than you expect:
   recompute it from the table and name that control. If text
   and table disagree, use the table, say so, and add a `conflicts` + `human_checks` entry.
2. Strength: keep the source's qualifiers (up to, may, theoretical, association); never upgrade correlation to cause.
3. Scope: application scenarios, mechanisms and comparisons only as far as the source states them.
4. Statistics for lay readers: see the genre card note (confidence intervals, relative vs absolute risk).
5. At least one explicit limitation from the source; figures/tables referred to only by numbers that exist.
6. Keep the results that weaken the headline (null findings, subgroups or sensitivity analyses that lose
   significance, trade-offs); every finding you name gets its number and comparison; no facts about the authors
   (nationality, institution) unless the material states them.
7. Reader-ready text: in a Chinese piece write figure/table references as 图1 / 表2 and only where the reader gains
   something; no English labels ("Fig 1", "Table 2"), no "见原论文……" pointers in a public article, no framing the
   material does not state ("一项新研究", "最新", "首次"). Translate mechanisms word by word from the source sentence
   (which object, where, when) before simplifying, and explain a study design by what was actually done
   (who or what was compared, when, how often).

## 4. Audit and fix (build)

`build` prints PASS/FAIL lines and issues:
- ERROR `number_not_in_source` / `unknown_figure_ref` / `too_long` / `too_short` / `no_limitation` /
  `section_missing` / `placeholder` / `internal_id_in_text`: fix all of them (a number you computed yourself: keep it and add it to
  `notes.json.derived_numbers` as {"value", "how", "from"}).
- Fact WARNs, fix every one that is real: `false_conflict` (you call a source percentage inconsistent, but
  a table pair reproduces it exactly: the source is right, use that control group and drop the conflict),
  `model_mix` (intervals of one table block quoted from different model columns: use one column for all rows and
  name it), `unsupported_advice` (reassurance or advice the material does not give).
- WARN `baseline_check` (the table pair that reproduces a percentage: does your sentence name that same control?),
  `qualifier_dropped`, `causal_upgrade`, `possible_overclaim`, `abbr_unexplained`: fix if real, else leave them.
Edit only the sentences concerned, then `build` again. Stop after 2 more rounds; remaining issues go to
`change_log.unresolved` (errors) or `change_log.heuristic_flags_for_review` (warnings) automatically.

## 5. Outputs (all under /app/output, produced by build)

| file | content |
|---|---|
| `result.json` | `case_id`, `status` (completed / partial / insufficient_evidence), `deliverable` (full text inline + file paths + length + preview), `preserved_facts` (every number in the text with source id, excerpt and treatment exact/rounded/derived; priority facts not carried with reason; locked terms; key claims with kind, scope words and strength in source vs text; source conclusions/limits no sentence links to), `evidence_map` (sentence -> source ids -> verbatim quote, strength), `change_log` (paragraph actions with reasons, term lock, edits, self-check rounds, human confirmation, material gaps, conflicts, unresolved), `uncertainty`, `run_report`; plus any other key the case's `output_contract` names |
| `deliverable.md` / `.docx` / `.html` | the clean editable text (tags removed) |
| `deliverable.pdf`, `deliverable_page-1.png` | rendered previews (LibreOffice, fallback browser/pandoc) |
| `deliverable_tagged.md` | the text with source tags, for review |
| `side_by_side.md` / `.html` | 逐段对照: each new paragraph -> sources + quotes; each source paragraph -> used/compressed/dropped + reason |
| `audit_report.json` | all audit findings |

If the case's `output_contract` has keys beyond the five standard ones, add their content under
`notes.json.extra_fields.<key>`; build copies them into result.json.

## 6. Exceptions (decide explicitly, record in notes.json)

| situation | what to do |
|---|---|
| no readable material (only title/DOI) | do not write from memory; `init` prints FAIL; write a short honest note as the draft, `material_gaps` explains, status becomes partial/insufficient_evidence |
| scanned PDF (no text) | try `pdftotext`; if empty, `tesseract page.png out -l eng+chi_sim` on `pdftoppm -r 150` pages; record OCR in `edits` |
| numbers disagree inside the material | `conflicts` entry; use each number with its own object/condition or name both; add a `human_checks` item |
| missing citations / unclear source of a claim in the material | keep the claim attributed to the authors ("作者认为"), list it in `human_checks` |
| length too short for all must-keep facts | keep evidence over background; record the conflict in `edits`/`conflicts`; never drop the limitation |
| genre conflicts with the evidence (e.g. promotional piece on preliminary data) | keep the evidence strength; tone down the genre; record in `edits` |
| unpublished / confidential material | add a `human_checks` item on release permission; do not add identifying details beyond the material |
| very long source (>150 paragraphs) | read abstract, results, discussion, tables, figure captions in full; `show --ids` for the rest on demand |

## 7. Files in this skill (relative to /skills/weekly-skill)

- `scripts/w17.py` — CLI (init, read, show, audit, build, check); library in `scripts/w17lib/` (`ingest.py`,
  `facts.py`, `audit.py`, `compile.py`, `render.py`, `textutil.py`)
- `scripts/w17lib/align.py` (links draft sentences to source paragraphs); `templates/` (optional plan fields)
- `references/genres.md` (genre cards, audience depth table), `references/method.md` (method, checks, limits)
- `examples/minimal/` (EXAMPLE on synthetic material: `input/`, `draft.md`, `notes.json`, `example-output/`)
- `README.md` (human usage), `EVIDENCE.md` (validation and limits), `VERSION.md`
