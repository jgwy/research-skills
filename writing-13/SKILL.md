---
name: grant-proposal-evidence-chain
description: "基金申请书写作 (grant proposal, NSFC-style seven elements 立项依据/科学问题/研究目标/研究内容/创新点/技术路线/研究基础与可行性). Use for ANY task whose input is /input/case.json about 基金申请书 / 写作14 / grant proposal drafting from papers and an organizer work order. Load before acting: scripted recipe that saves result.json early, verifies every quote and number against the material, and checks goal-WP-milestone-metric alignment, months, unit cap, risks and confirmations."
---

# Grant proposal evidence chain (基金申请书 七要素 + 可核验证据链)

## RUN RECIPE (follow in order; ~12-20 requests, finish before ~700 s)

`S=/skills/weekly-skill` (if absent: the directory that contains this SKILL.md). All scripts are Python 3 stdlib.

**Do not read the scripts** (`gp_*.py`): run them; their printed output and `check_report.md` say everything you need,
and reading code costs requests and context. **Do not call `read_image` or open PNG/PDF files**: assume a text-only
model (the call errors), and the previews are for human readers. Read text files only.

1. **Prep + skeleton (1 request).** `python3 $S/scripts/gp_prep.py`
   (defaults: `--case /input/case.json --work /app/work/gp --out /app/output`). It extracts every material file
   (material.json paragraph ids, PDF pages, XML, DOCX, TXT) into numbered blocks, reads the organizer work order into
   `constraints.json`, and writes an honest `/app/output/result.json` skeleton (all `output_contract` keys + case_id).
2. **Read (1-2 requests).** Tool output over ~8 KB may be cut, so prep splits the digest into
   `/app/work/gp/digest_part_NN.md` (<= 6.5 KB each). Read ALL parts plus `$S/templates/proposal_src.md` (the authoring
   format) as parallel tool calls in one turn. Optional: `/app/work/gp/facts_candidates.md`; search omitted text with
   `grep -i word /app/work/gp/sources.jsonl`. The digest's **Consistency scan** lists abstract numbers that the main
   text never repeats, each with the closest body sentence: decide for each whether it is a real conflict (same
   quantity, different value). For a conflict write one `@claim` per location, state the discrepancy in the text
   where the value is used, and add a `@gap` naming both values and both locations; never pick one silently.
3. **Write the plan file first (1 request).** Create `/app/work/gp/proposal_src_1_plan.md` with `@meta`, 12-25
   `@claim` blocks (exact quotes from the digest), `@question`, exactly N `@goal` (N from constraints, usually 3),
   `@wp`, `@milestone`, `@metric` (with `criterion:`), >=3 `@risk`, >=2 `@confirm`, `@gap`, `@change`.
   Run `python3 $S/scripts/gp_build.py --no-pdf` once: fix plan ERRORs (QUOTE_NOT_FOUND, STATEMENT_NUMBER,
   WP_MONTHS, UNIT_CAP, GOAL_NO_*, METRIC_CRITERION, META_GOAL). SECTION_MISSING errors are expected at this point.
4. **Write the seven sections in two files (2 requests).** `/app/work/gp/proposal_src_2a_text.md` = `@section
   background`, `question`, `goals`, `content`; `/app/work/gp/proposal_src_2b_text.md` = `innovation`, `route`,
   `foundation`. Total ~1900-2100 汉字 (builder margin 1545-2400 for a 1500-2500 order). Rough budget, so you do
   not burn trim rounds (shift up to ~30% between sections where the substance is): background ~450, question ~250,
   goals ~250, content ~400, innovation ~250, route ~400, foundation ~300. Write complete, connected sentences
   (subject, verb, reason); never compress a paragraph into colon-led keyword strings to save characters: a reviewer
   must be able to paste the text into a real application. If SIZE says cut, delete whole low-value sentences
   (repetitions between sections, restated work-order text) instead of telegraphing. **Write as the domain expert you are**: pick the sharpest question the evidence supports, argue it,
   choose designs and controls you would defend in review. The plan ids and markers are bookkeeping for the checker;
   they must not shape the science or flatten the prose.
5. **Build, fix, rebuild (2-6 requests).** `python3 $S/scripts/gp_build.py`. Exit 0 = no ERROR. For each ERROR edit the
   *src* files (never the outputs) and rebuild. At most 3 fix rounds. **As soon as a build shows ERROR=0, go to step 6: do not fix WARNs** (each extra round costs ~30-60 s).
6. **Finalize (1 request).** `python3 $S/scripts/gp_build.py --final` (saves result.json first, then renders the
   PDF/PNG previews within a 40 s budget; previews render only with `--final`). Then reply with a
   3-line summary: status, size, checks. Do not hand-edit result.json afterwards.

**Time guard.** Every build prints `elapsed=`. If elapsed > 600 s, stop fixing and run step 6 immediately; a build with
remaining ERRORs still writes every output with `status: partial` and lists the open issues honestly.
If a script crashes, read the traceback, fix the src file; never fall back to writing result.json by hand unless
the scripts cannot run at all (then: write result.json with every output_contract key, status "failed", reason).

## What the outputs are (all in /app/output)

| file | content |
|---|---|
| `proposal.md` | annotated draft: seven sections, paragraph ids 〔BG1〕, evidence markers [C#], plan markers [G#][WP#][K#], appendices A-E (goal-WP-milestone-metric matrix, planning units with total vs cap, risks + fallbacks, human confirmations + gaps, paragraph-claim-source map) |
| `proposal_clean.md` | the same seven sections without markers, ready to paste into an application form |
| `proposal.docx` / `proposal.pdf` / `proposal_page-1.png` / `proposal.html` | editable Word file and rendered previews |
| `evidence_map.csv` | three-level map: section → paragraph → claim → kind/status → file/page/block → verbatim quote → verification |
| `plan_matrix.csv` | G → WP → months/units → method/input/output → milestones → metrics |
| `check_report.md/json`, `change_log.md` | every automatic check (ERROR/WARN) and the build history; decisions, confirmations, gaps |
| `result.json` | case_id + every output_contract key: `deliverable` (full text per section + matrix + units + risks), `preserved_facts` (verified quotes with location), `evidence_map`, `change_log` (actions, human confirmations, gaps, unresolved issues), `uncertainty`, `checks` |

## Writing rules the checker enforces (and why)

- **Attribution (查得到 / 已完成 vs 拟开展).** Results of the supplied paper belong to its authors: write
  "<第一作者姓>等报道……[C1]" (name the first author, e.g. "Olsen等"; vary with "该研究"/"文献[n]" instead of
  repeating "原文作者等" in every sentence), never "我们/本团队/申请人已……". In a Chinese draft write conditions and
  statistics in Chinese form (25 ℃, 95% CI 0.4～2.1, 每周), not English phrases copied from the paper; English
  stays only inside `quote:` lines. The checker flags any sentence where 我们/本团队/申请人/课题组
  + 已/完成了/建立了/具备/拥有 appears without a [H#]/[X#] gap marker (APPLICANT_DONE_CLAIM). Plans use 拟/将/计划.
  Equipment, ethics approval, funding decisions, team members: never asserted; they go to `@confirm`/`@gap`.
- **Every number traceable, in Arabic digits.** Quantities taken from the source (multiples, shares, thresholds) are
  written as digits exactly as the source gives them (2倍, 15%), never as Chinese numerals (CN_NUMERAL), so the number
  check can verify them. `@claim` statements may only contain numbers from their quoted block
  (STATEMENT_NUMBER); a paragraph may only contain numbers from the claims it cites or from the plan blocks
  (UNSOURCED_NUMBER). Keep units, sample sizes, conditions (e.g. test method, control group, sample size) exactly as in the source.
- **Quotes are verbatim.** `quote:` must be an exact substring (>= 6 chars, original language) of the cited block;
  the checker relocates it if you named the wrong block and fails it if it exists nowhere (QUOTE_NOT_FOUND).
- **No unverifiable superlatives (说得准).** 首次/首创/国际领先/填补空白/突破性… are errors (HYPE). State the concrete
  difference to a named prior work [C#]: what it did, what it did not, what this plan adds, why that is hard, why
  feasible.
- **One-to-one plan (对得上).** Exactly N goals; every goal has a WP, a milestone and a metric; every G# appears in
  研究目标, 研究内容 and 技术路线; every WP# appears in 研究内容 and 技术路线; months within the period; units sum <= cap.
  Metrics are evaluation plans ("以……检验……是否……"), never promised results (METRIC_GUARANTEE).
- **立得住.** 立项依据 = three moves: what others achieved (numbers+conditions, cited) → what remains unknown
  (limitations the paper states or does not report; tag [X#]) → why now / why this proposal (only material-backed;
  applicant advantages without evidence → [H#]). No policy slogans.
- **创新点 = the applicant's delta beyond the supplied paper.** The paper's own novelty over its references belongs
  to its authors; restating it as "本方案" is misattribution. Say what this plan adds that the paper did not do.
- **Plan within reach.** Scope the plan to what the period, the unit cap and the material can support: one cohort or
  test series per goal, protocols and measurement times exactly as the paper states them when you reuse them, and
  every method, instrument or facility the paper does not use listed as a `@confirm` resource item. A promise made in
  创新点 or 科学问题 (a longer follow-up, an extra outcome) must appear in a WP, milestone and metric.
- **Goals are science.** Traceability, evidence maps and annotation are how the draft is written, never a research
  goal or innovation (META_GOAL). Each metric states a `criterion:` (what result counts as support).
- **科学问题** = one core question + sub-questions mapped to G1..GN + an explicit boundary (不研究……).
- **研究基础与可行性** = 能力—证据—关系 chain. Published methods are a reproducibility basis credited to their
  authors, not the applicant's track record; applicant results/platform/team are human-confirmation items.
- **Every paragraph carries a marker** (PARA_UNANCHORED otherwise), so a reviewer can go paragraph → element → evidence.

## Exception handling

| situation | action |
|---|---|
| no /input/case.json | `gp_prep.py --case <the json you find under /input>`; if none, write result.json with status "failed" and the reason |
| PDF yields no text (scanned) | prep reports PROBLEM; try `ocrmypdf`/`tesseract` if present; otherwise treat content as unavailable, add `@gap`, never guess |
| material.json and PDF both present | cite material.json paragraph ids; PDF blocks remain searchable for quote verification |
| no work order / unclear guideline | defaults: seven elements, 3 goals, 12 months, 1500-2500 汉字; add `@confirm` "资助指南不明" |
| numbers conflict between sources | cite both claims, state the conflict in text, add `@gap`, do not average or choose silently |
| overlong material | digest is capped; `grep -i 'keyword' /app/work/gp/sources.jsonl` for omitted blocks |
| English case | write in English; size is counted in words; same markers and checks |
| domain label disagrees with material | trust the material; record the mismatch as `@gap` |
| renderer missing | build tries LibreOffice → Chromium → Playwright → pandoc/xelatex; if none works, proposal.html is the preview and result.json says so |

## Files in this skill

`scripts/gp_prep.py` (extract + constraints + skeleton), `scripts/gp_build.py` (check + render + result.json),
`scripts/gp_lib.py` (shared logic), `templates/proposal_src.md` (authoring format), `references/checklist.md`
(seven-element checklist and reviewer self-check, reusable by humans), `docs/USAGE.md`, `docs/METHOD.md`,
`examples/minimal/` (EXAMPLE ONLY: toy input, src files and the outputs they produce), `EVIDENCE.md` (validation
and limits), `CHANGELOG.md`. Version 1.4.0.
