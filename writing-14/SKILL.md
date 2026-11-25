---
name: research-proposal-planner
description: "Use for any 开题报告 / 研究计划书 / research proposal or study-plan task, incl. every /input/case.json run for topic 写作15 开题报告与研究计划书. Load before acting. You draft the proposal from the sources and the brief; scripts index inputs, flag impossible source statistics and an infeasible or incomplete brief, check citations, numbers, quotes, the seven elements, question-milestone table, risks, period and budget, and render result.json, .md, .docx, Gantt and PDF/PNG previews."
---

# Research proposal planner (开题报告与研究计划书), draft-first

**You write the proposal; the scripts check and render it.** Read the material like a careful supervisor, choose
the gap and the questions yourself, and write the whole proposal freely in Markdown. The scripts catch what a
script can catch (a number not in the paragraph you cite, an impossible statistic in the source, a schedule beyond
the period, a missing budget total, a brief gap nobody asked about) and put your strongest claims next to their
sources for one last reading check. Passing them does not make the proposal good; they never tell you what to study.

## Run recipe (about 8-12 requests; aim to finish within ~7 minutes; hard cap 900 s)

Skill directory: `/skills/weekly-skill` (otherwise the directory holding this file). Never write inside it.
Do not open the scripts: everything they check is listed below.

1. `python3 /skills/weekly-skill/scripts/prep.py /input/case.json` indexes every input file into citable units
   (e.g. `<paper>-P012`, `notes:L3`, `CASE:...`, `<guide-file>:period_months`), writes an early result.json, extracts
   the brief's period, budget, people, length and counts (from case.json and any guide/work-order file), and prints
   `BRIEF GAP` lines for anything the brief does not give.
2. Read all pages in ONE turn (one `cat` of every `digest_*.md` and `audit*.md` in `/app/work/rp/`). Use
   `grep -n "<word>" /app/work/rp/sources.jsonl` for a full paragraph. audit.md lists, in this order:
   - **the brief's envelope** (period, budget, people), what it does not give, and demands that cannot fit it;
   - **impossible or inconsistent statistics** in the source (values outside their valid range, numbers that
     disagree between places);
   - abstract figures to trace to their test and condition, comparative claims to check, garbled tables, a domain
     label that disagrees with the paper, and the limits, confounds and open questions the source states itself.
3. Think, then write `/app/work/rp/draft.md` in ONE file write: the complete proposal in the brief's language
   (see "What the draft must contain"). Cite the source unit id after every sentence that reports the material,
   e.g. `……提高了 N%[<paper>-P0xx]`, exactly as the digest shows the ids.
4. `python3 /skills/weekly-skill/scripts/finish.py` checks the draft, renders everything, rewrites result.json,
   starts the PDF preview in the background, and ends with a NEXT line.
5. If NEXT lists ERROR lines: edit draft.md (a short python replace, or rewrite it) and run finish.py again. Fix
   errors; warnings are optional. One or two rounds are normal.
6. On the first clean run NEXT asks you to `cat /app/work/rp/review_sheet.md` once: your claims that carry numbers,
   comparisons or "only/never/all" words, each next to the paragraph it cites. Fix real misreadings (wrong group,
   condition, time point, baseline, n or direction; a dropped qualifier; "only once" that the source contradicts),
   run finish.py again, then reply. If nothing needs fixing, reply at once.
7. Reply with 3-5 lines: status, errors and warnings, output files. Never edit files in `/app/output` by hand
   (finish.py renders all of them, the Gantt chart and docx included). Assume a text-only model: never open
   PNG/PDF files and do not wait for previews.

## What the draft must contain (finish.py checks the starred items)

- The brief's section titles in its order; default 研究背景与研究缺口, 问题定义, 研究目标, 技术路线, 阶段计划,
  风险与备选方案, 预期成果与考核方式 (English: Background and gap, Problem definition, Objectives, Technical route,
  Stage plan, Risks and fallbacks, Expected outcomes).*
- A **question-objective-route-milestone table**: 研究问题 | 研究目标 | 技术路线步骤/工作包 | 里程碑(月) | 考核指标与判据.*
- A **schedule table**, one row per work package: `WP1 | 内容 | M1–M2 | 交付物`. It is drawn as the Gantt chart.
  Every month inside the period.*
- A **budget table** with a 合计 row inside the cap, each line naming its work package, when the brief gives a
  budget.* With no budget given, do not write money amounts at all: list the resource needs (items, quantities,
  machine or instrument hours) and ask for the budget in the confirmation list.
- A **risk table**: 风险类别 | 风险 | 触发信号 | 影响范围 | 备选方案 | 决策时点, covering data, method, schedule and
  ethics/compliance (say why one does not apply).*
- Appendices after the body, headings starting with 附录/附表: material problems and conflicts; a **human-confirmation
  list** (what, why, who decides, by when)*; a change log of content decisions. finish.py appends a claim-to-source
  evidence map if you add none.
- Length: when the brief sets one, the body (first section to the appendices, headings and tables included) must
  fit it. Move long tables to an appendix if the body would run over.

## What makes a strong proposal here

- **The plan fits the brief (排得开).** Months within the period, a budget within the cap with a small reserve, the
  effort of the people who actually do the work, sampling seasons and approval lead times counted. If the brief's
  own demands cannot fit its resources, show the 约束核算 as a short table, plan what fits in the body, and leave the
  rest to the requester in the confirmation list. Never let the schedule run past the period.
- **A missing or vague brief is asked, not invented.** No period, budget, people or data access given: plan with
  an explicit assumption (marked 假设) and list the questions for the requester (period, budget, data access,
  people, guideline) in the confirmation appendix.
- **The gap comes from the source itself:** a limit, confound, untested condition or open question the paper
  states, or a conflict between the paper and other material. Weigh two or three candidates; say why the chosen one
  matters and fits the period, budget and people. Known (with numbers and ids) → unknown → to verify.
- **Questions can fail:** 1-3 questions (the brief's number); each has a hypothesis and an observable result that
  would reject it. A test that passes on a null result is not a test. Each objective names metric, threshold and its
  basis (a source value or a stated assumption), sample, control and time point.
- **Read before you use a number:** which test, sample, condition, treatment, time point and comparison baseline
  does it belong to? Keep that qualifier. Check comparative words ("double", "up to") against the table, and
  abstract values against the table (audit.md flags differences). Report an impossible or garbled
  value as a material problem; do not build on it. Do not claim the source measured something only once, or never,
  without checking every paragraph.
- **Attribution:** the paper's results belong to its authors (原作者报道 / 文献显示); all new work is planned
  (拟/将); no "我们已…", no "本课题组复算原文…"; no invented applicant data, equipment, approvals, prices, sites or
  dates. Unknowns become human-confirmation items.
- **Conflicts:** where notes or the brief contradict the paper, or the domain label is wrong, say so, cite both
  sides, do not silently pick one, add a confirmation item.
- **One set of figures:** every month, sample count, budget line and FTE agrees wherever it appears.
- **A human reader:** never mention this workflow in the proposal (no script, file or skill names, no "automatic
  checks"); the change log records content decisions only.

## What finish.py checks (plain words)

- A bracketed id must be a real source unit; your own labels (RQ1, WP2, H-05) are fine.
- In a sentence that reports the source, every source number appears in a unit cited in that sentence. Numbers up
  to max(12, period) and the brief's own numbers are free. English quotations in quotation marks are verbatim.
- No planned or source work written as the applicant's completed work; superlatives (首次, 国际领先, 填补空白) warned.
- The seven elements, the question-milestone table, the risk table (trigger, fallback, decision time, four
  categories), the confirmation list, a budget table with a total when a budget is given, the brief's gaps asked in
  the confirmation list, body length, months within the period, budget total within the cap.

## Inputs and outputs

- **Input:** `/input/case.json` (task_instruction, output_contract, an optional organizer block) plus material files:
  material.json, PDFs, docx, md/txt notes, csv, and guide or work-order JSON files. The organizer block or guide is
  the brief. Trust the material, not the domain label.
- **Output in `/app/output`:** proposal.md, proposal.docx, proposal.pdf and preview PNGs, gantt.png/svg,
  evidence_map.json/csv, check_report.md/json, run_manifest.json, and result.json with every output_contract key:
  deliverable (files plus the full text), preserved_facts (cited sentences whose source numbers were verified),
  evidence_map (claim → unit id → location → excerpt), change_log (your change log plus the check history), plus
  case_id, status and uncertainty (confirmation items, material problems, brief gaps, open errors).

## Exception handling

| situation | action |
|---|---|
| no /input/case.json | prep writes result.json with status input_error; report it and stop |
| brief gives no period/budget/people | plan with marked assumptions; ask in the confirmation list (checked) |
| brief infeasible | 约束核算 table, what fits in the body, the rest in the confirmation list |
| impossible or inconsistent statistic in the source | list it under material problems; do not use the value |
| scanned PDF or unreadable file | write from what exists, mark the gap, status partial |
| finish.py keeps failing or time is short | stop and reply; result.json already holds the last check (status partial) |

Version 3.1.2. Stdlib Python ≥ 3.8. Optional tools: pdftotext, LibreOffice, pdftoppm, matplotlib, pandoc. Method,
validation and limits: `docs/METHOD.md`, `EVIDENCE.md`; checklist: `checklists/proposal_checklist.md`.
