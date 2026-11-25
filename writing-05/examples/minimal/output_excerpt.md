# EXAMPLE ONLY: short excerpt of what `build` writes for the synthetic example

Not a real publication. Produced by `scripts/evidence_kit.py build --no-render` from
`input/` + `work/ledger.json` + `work/draft.md`; regenerate the full outputs with the commands in `docs/USAGE.md`.
Rows and fields are truncated here on purpose.

## deliverable.md (claim list, first 3 rows)

| ID | 论断 | 来源类型 | 支撑 | 强度 | 适用条件/不确定性 |
|---|---|---|---|---|---|
| C1 | Coated and uncoated groups had three coupons each, immersed in 3.5 wt% NaCl at 25 C for 30 days, without a statistical test. | method | supported | A | 3.5 wt% NaCl, 25 C, 30 days |
| C2 | At 25 C, mean mass loss after 30 days was 0.42 mg/cm2 for coated vs 1.10 mg/cm2 for uncoated coupons. | own_result | supported | B | 25 C immersion only; variance not reported |
| C3 | At 60 C the coated coupons blistered and their mass loss (0.95 mg/cm2) approached that of uncoated coupons. | own_result | supported | B | 60 C |
| ... | | | | | |

## deliverable.md (evidence table, first 2 rows)

| 论断 | 来源定位 | 原文摘录（逐字） | 核验 | 强度理由 |
|---|---|---|---|---|
| C1 | EX-P003 / Methods | Three coated and three uncoated coupons were immersed in 3.5 wt% NaCl at 25 C for 30 days; no statistical test was performed. | exact | method statement reported directly by the authors |
| C2 | EX-P004 / Results | Mean mass loss was 0.42 mg/cm2 for coated coupons and 1.10 mg/cm2 for uncoated coupons after 30 days. | exact | single study, n = 3 per group, no statistical test, no dispersion reported |
| ... | | | | |

## result.json (top-level keys, values truncated)

```
case_id          "EXAMPLE-NOT-A-TEST-CASE"
deliverable      {"type": "文献证据驱动段落（示例）", "language": "zh", "title": "EXAMPLE: 硅烷涂层对钢试样耐腐蚀性的影响（示例，非正式案例）", "manuscript": "## 示例 ...
preserved_facts  [{"value": "3.5", "claim_id": "C1", "context": "Coated and uncoated groups had three coupons each, immersed in ...
evidence_map     [{"claim_id": "C1", "claim": "Coated and uncoated groups had three coupons each, immersed in 3.5 wt% NaCl at 2 ...
change_log       {"actions": [{"step": "ledger", "detail": "EXAMPLE: 7 claims; abstract generalisation downgraded to C and reco ...
status           "complete"
overall_strength null
uncertainty      {"gaps": ["No data beyond 30 days or outside the laboratory (C7).", "No dispersion or statistical test for mas ...
verification     {"kit_version": "1.4.3", "checked_at": "2026-11-03T18:08:05Z", "errors": 0, "warnings": 0, "stats": {"claims": ...
run_report       {"started_at(init)": "2026-11-03T18:08:05Z", "built_at": "2026-11-03T18:08:05Z", "elapsed_s_since_init": 0.484 ...
generated_by     "evidence-ledger skill 1.4.3"
```

## verification_report.md (summary line)

- claims: 7, evidence rows: 9, errors: 0, warnings: 0
