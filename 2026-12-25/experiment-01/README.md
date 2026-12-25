# 实验方案生成与优化 (experiment-plan-generator v5.0.0)

Lean, fast, zero-truncation Skill combining the clean output footprint of v1.0.0 (`result.json` with `case_id`, `output_contract`, `sources`, `computed`, `verification`, `run_record` + clean Markdown-table `report.md`, zero sidecar bloat) with exact minimum-makespan exclusive scheduling, bill-parity checks, missing-price lower-bound/headroom checks, and exact stdlib noncentral-t power/MDE quadrature.

## Files

- `SKILL.md` — Ultra-lean 5-step workflow (`<= 6.9 KB`, well under 8,192 B tool-output truncation caps).
- `SUBMISSION.md` — Submission overview (好任务 / 好作品 / 好效果) grounded in verified replay runs.
- `GITHUB_URL.txt` — Public GitHub link pointing to this submission directory.
- `scripts/scan_case.py` — Compact locator-preserving input scanner & extractor.
- `scripts/exp_find.py` — Targeted regex/page search over extracted long PDFs/documents.
- `scripts/bookings.py` — Minimum-makespan branch-and-bound joint-booking scheduler (`exclusive`, `windows`, multi-unit `units`, `hold_during_wait`, `lead_time_days`, `not_before`, `finish_by`, critical-path recovery, failure diagnostics).
- `scripts/plan_audit.py` — Deterministic cost/time/domain/capacity/`max_per_day`/bill-parity/relaxation calculator (`calc`).
- `scripts/plan_stats.py` — Exact stdlib noncentral-t Simpson quadrature matching `scipy.stats.nct` to `<= 1.61e-8` + unit conversion.
- `scripts/exp_dates.py` — Working-day / calendar-day milestone chain helper.
- `scripts/exp_finalize_v5.py` — Clean merger, 6-dimension & verbatim-quote verifier, and Markdown-table `report.md` generator (no `report.html` or sidecar bloat).
- `scripts/exp_lib.py` — Shared stdlib-first loaders and `output_contract` normalizer.
- `templates/` — Reusable `control_matrix.md`, `risk_register_checklist.md`, `parameter_contract_checklist.md`.
- `examples/minimal/` — Synthetic runnable optical-coating example (not a real lab or formal test case).

## Dependencies

Python 3.9+ standard library only. Optional: PyMuPDF / `pdftotext` / `openpyxl` / `scipy`.

## Usage

```bash
python3 scripts/scan_case.py --input /input --work /app/work
python3 scripts/exp_find.py "keyword" --file <name>
python3 scripts/plan_audit.py calc /app/work/plans.json --work /app/work --out /app/output
python3 scripts/plan_stats.py paired --n 3 --delta 1.5 --sd-diff 0.6 --alpha 0.05
python3 scripts/exp_finalize_v5.py --input /input --work /app/work --out /app/output
```

## Limits

Planning rates and booking windows are prospective inputs, not live vendor quotes or safety/ethics approvals. Does not replace literature reviews, raw data modeling, manuscript writing, or human biosafety/IRB sign-offs.
