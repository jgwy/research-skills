# Seven-element checklist and reviewer self-check (基金申请书 七要素自查表)

Reusable by people as well as agents. Column "auto" says which item `scripts/gp_build.py` checks mechanically
(code in check_report.md); the others are judgement items for a human reviewer.

## A. Element checklist

| # | element | must contain | typical failure | auto |
|---|---|---|---|---|
| 1 | 立项依据 | (a) what prior work achieved, with numbers + conditions + source; (b) what is still unknown, stated as a concrete gap; (c) why now / why this team, only with evidence | policy slogans; prior results written as own work; gap = "研究较少" | APPLICANT_DONE_CLAIM, UNSOURCED_NUMBER, HYPE |
| 2 | 科学问题 | one core question, answerable, bounded (object, variable, measurable outcome), split into sub-questions that map to the goals; an explicit "not studied" boundary | question too broad, or an engineering task in disguise; mismatched to methods | (judgement) |
| 3 | 研究目标 | N goals (work order), each verb + object + checkable outcome + metric id | goals are activities ("开展研究"), or 3 goals vs 2 routes | GOAL_COUNT, GOAL_NO_METRIC, GOAL_NOT_IN_SECTION |
| 4 | 研究内容 | one block per work package, same order as goals: variables, controls, sample sizes, outputs | method-name lists without inputs/outputs | WP_NOT_IN_SECTION, WP_FIELD |
| 5 | 创新点 | 2-3 points, each: named prior work [C#] → what it did not do → what is new here → why hard → why feasible | 首次/国际领先/填补空白 | HYPE, HYPE_SOFT |
| 6 | 技术路线 | time-ordered steps, input → method → output, milestones (month), decision points, risks with fallbacks | flowchart words without timing or decisions | WP_MONTHS, MS_MONTH, RISKS, RISK_FALLBACK |
| 7 | 研究基础与可行性 | chain 能力 → 证据 → 与本研究的关系; published methods credited to their authors; applicant results, platform, team only with evidence or as confirmation items | "我们已具备…" without evidence | APPLICANT_DONE_CLAIM, CONFIRM_APPLICANT |

## B. Cross-element consistency (对得上)

- [ ] number of goals = number required; each goal ↔ ≥1 WP ↔ ≥1 milestone ↔ ≥1 metric (GOAL_NO_WP/MS/METRIC)
- [ ] each G# cited in 研究目标, 研究内容, 技术路线; each WP# in 研究内容 and 技术路线
- [ ] all months inside the period; milestone inside its WP window (MS_OUTSIDE_WP)
- [ ] planning units / budget sum ≤ cap, shown as items + total (UNIT_CAP)
- [ ] metrics are evaluation plans (how it will be tested), not promised outcomes (METRIC_GUARANTEE)

## C. Evidence (查得到)

- [ ] every paragraph carries at least one marker (PARA_UNANCHORED)
- [ ] every quote is verbatim in the cited block (QUOTE_NOT_FOUND / SOURCE_RELOCATED)
- [ ] every number in a claim statement is in its quote's block (STATEMENT_NUMBER)
- [ ] every number in the text comes from a cited claim or the plan (UNSOURCED_NUMBER / NUMBER_UNCITED)
- [ ] published results named as such (ATTRIBUTION); 已发表 vs 拟开展 never mixed
- [ ] gaps, conflicts and things only the applicant can supply are listed (CONFIRM_APPLICANT, CONFIRM_FUNDER, GAPS)

## D. Reviewer-perspective questions (评审人视角, judgement)

1. After reading 立项依据 only, can I say what is known, what is missing and why it matters now?
2. Could the core question be answered "yes/no/how much" by the planned experiments?
3. If WP2 fails, does G3 still make sense? Is there a decision point?
4. Is each innovation point a difference to a specific earlier result, or an adjective?
5. Which sentences would I strike as unverifiable? (They should be in check_report.md or the confirmation list.)

## E. Sheet for comparing two drafts

| criterion | 0 | 1 | 2 |
|---|---|---|---|
| seven elements present with substantive text | <5 | 5-6 | 7 |
| body size within the required range | far off | ±15% | inside |
| numbers traceable to a quoted source location | none | some | all (script-verified) |
| author results vs applicant work separated | mixed | mostly | always, with confirmation items |
| goals ↔ WPs ↔ milestones ↔ metrics one-to-one | no | partial | checked, no orphans |
| months within period and units ≤ cap, with sum shown | no | stated, unchecked | table + total, checked |
| ≥3 risks with fallbacks, ≥2 human confirmations | no | partial | yes |
| no unverifiable superlatives | several | one | none |
| result.json has every output_contract key with real content | no | partial | yes |
