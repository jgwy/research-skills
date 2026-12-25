# 实验方案生成与优化 (experiment-plan-generator v4.0.0)

Lean, zero-truncation, 100%-completion Skill for `generate_and_revise_plan` tasks. Pure Python 3.9+ stdlib; 100% UTF-8 text files.

## Files

- `SKILL.md` — Concise 5-step mechanical workflow (`7,238 B`, safely below 8,192 B tool-output truncation caps).
- `SUBMISSION.md` — Submission overview (好任务 / 好作品 / 好效果) with verified blind A/B replay scores.
- `GITHUB_URL.txt` — Public GitHub link pointing to this submission directory.
- `scripts/scan_case.py` — Compact locator-preserving input scanner & extractor (inlines short files to save turns; never writes fake draft `result.json`).
- `scripts/bookings.py` — Minimum-makespan branch-and-bound joint-booking scheduler (`exclusive`, `windows`, multi-unit `units`, `hold_during_wait`, `lead_time_days`, `not_before`, `finish_by`, critical-path recovery, failure diagnostics).
- `scripts/plan_stats.py` — Exact stdlib noncentral-t Simpson quadrature for power, sample-size, MDE (two-sample t, paired t, Bonferroni multi-arm), cost-vs-power tradeoff, and unit conversion. Verified to `1e-5` against `scipy.stats.nct`.
- `scripts/plan_audit.py` — Single-call deterministic calculator (`calc`) with bill-of-materials parity, missing-price lower-bound & conservative-headroom warning (`< 10%`), `max_per_day`, domain checks, relaxation hints, plus contract/quote/6-dimension verifier and `report.md` generator (`check`).
- `scripts/exp_finalize_v4.py` — Merges `core.json` + `audit.json` + `ledger.json`, verifies `case_id`/`output_contract`/verbatim quotes/decision gates/6 dimensions, writes `result.json`, `verification.json`, executive table-rendered `report.md`, and offline `report.html`.
- `scripts/exp_dates.py` — Working-day / calendar-day milestone chain helper.
- `scripts/expkit.py` — Standalone zero-DSL Python helper (`cost_ledger`, `check_domain`, `power_summary`, `schedule_exclusive`, `convert_unit`).
- `scripts/exp_lib.py` — Shared stdlib-first loaders and `output_contract` normalizer.
- `templates/` — Reusable `control_matrix.md`, `risk_register_checklist.md`, `parameter_contract_checklist.md`.
- `examples/minimal/` — Synthetic runnable optical-coating example (not a real lab or formal test case).

## Quick Verification

```bash
python3 scripts/plan_audit.py calc examples/minimal/spec.example.json --work /tmp/v3_demo_w --out /tmp/v3_demo_o
python3 scripts/plan_stats.py paired --n 3 --delta 1.5 --sd-diff 0.6 --alpha 0.05
python3 scripts/plan_stats.py convert --value 50 --from mg/L --to uM --mw 320.5
```

## Limits & Failure Handling

- Pure Python 3.9+ stdlib; optional PyMuPDF/`pdftotext`/`openpyxl` used only if installed.
- `bookings.py` bounds search at `max_nodes=8000` and reports `optimal_in_model`, `bounded_best`, or `search_limit` honestly (never falsely claiming infeasibility).
- Missing prices/SDS/SD are surfaced in `missing_information` + `confirmations`, never invented.
