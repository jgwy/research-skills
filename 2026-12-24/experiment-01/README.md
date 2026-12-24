# 实验方案生成与优化 (experiment-plan-generator v2.2.0)

Turns a research goal, scientific source documents, prospective resource/price/booking contracts, finite parameter domains, and versioned candidate plans into one executable, schedulable, verifiable experimental plan covering all six required dimensions: hypotheses & variables, confounder-matched controls, equipment/materials, time/cost schedule, parameter domains, and risks/exceptions/confirmations.

## Files & Resources (21 UTF-8 text files, stdlib Python only)

- `SKILL.md` — Agent execution workflow (v2.2.0, anti-truncation 3-split model + front-loaded 6-dimension `answer_1.json` safety checkpoint).
- `SUBMISSION.md` — Submission overview (好任务 / 好作品 / 好效果) grounded in verified blind A/B replay results.
- `GITHUB_URL.txt` — Public repository link pointing to this submission directory.
- `scripts/exp_prepare.py` — Input inventory, locator-preserving extraction (`PDF`/`DOCX`/`XLSX`/`CSV`/`JSON`/`MD`/`MAT`), and draft `result.json`.
- `scripts/exp_find.py` — Targeted regex/page search over extracted inputs.
- `scripts/bookings.py` — Bounded branch-and-bound **minimum-makespan** joint-booking scheduler for exclusive and multi-unit resources with `windows`, `hold_during_wait`, `lead_time_days`, `not_before`, `finish_by`, critical-path recovery, and failure diagnostics.
- `scripts/plan_calc.py` — Deterministic cost/time/domain/capacity/per-day-load ledger, bill-of-materials parity warnings across candidate versions, weighted comparison with sensitivity, grid search, and relaxation hints.
- `scripts/plan_stats.py` — Pure stdlib exact noncentral-t statistical power, sample-size, MDE (two-sample t, paired t, multi-arm Bonferroni ANOVA), cost-vs-power tradeoff, and unit conversion helper.
- `scripts/exp_dates.py` — Working-day / calendar-day milestone chain calculator.
- `scripts/exp_finalize.py` — Contract mapper, locator & verbatim-quote verifier, 6-dimension rigor auditor, `result.json` + `report.md` (optional `report.html`/`pdf`/`png`).
- `scripts/exp_lib.py` — Shared stdlib-first loaders and `output_contract` normalizer.
- `templates/model.template.json`, `templates/answer.template.json` — Model and structured output schemas (invented placeholders).
- `templates/control_matrix.md`, `templates/risk_register_checklist.md`, `templates/parameter_contract_checklist.md` — Reusable scientific planning checklists.
- `examples/minimal/` — Minimal invented example (`EXAMPLE.md`, `case.example.json`, `model.example.json`, `answer.example.json`).

## Dependencies & Installation

- Python 3.9+ standard library only. No third-party packages required.
- Optional system tools for richer extraction/preview (gracefully skipped if absent): PyMuPDF / `pdftotext` / `tesseract`, `openpyxl`, `scipy`, `pandoc`, LibreOffice, `pdftoppm`.

## Standalone Usage

```bash
python3 scripts/exp_prepare.py --input /path/to/case --work /path/to/work --out /path/to/out
python3 scripts/plan_calc.py --model /path/to/work/model.json --work /path/to/work --out /path/to/out
python3 scripts/plan_stats.py two-sample --delta 10 --sd 6 --alpha 0.05 --power 0.80
python3 scripts/plan_stats.py convert --value 50 --from mg/L --to uM --mw 320.5
python3 scripts/exp_dates.py chain 2027-01-04 "order:+0wd" "deliver:+3wd" "run:+2wd" --end 2027-01-15
python3 scripts/exp_finalize.py --profile generate --input /path/to/case --work /path/to/work --out /path/to/out
```

## Minimal Example

Run from the skill root:

```bash
python3 scripts/plan_calc.py --model examples/minimal/model.example.json --work /tmp/exp01_demo_work --out /tmp/exp01_demo_out
python3 scripts/plan_stats.py paired --n 3 --sd-diff 0.12 --alpha 0.05 --power 0.80
```

See `examples/minimal/EXAMPLE.md` for expected ledger output (synthetic optical-coating case, not a real lab or formal test case).

## Scope, Limits & Failure Handling

- **In scope**: Experimental plan generation, candidate-version auditing/revision, joint exclusive-resource scheduling, cost/time/domain verification, power/MDE sizing, risk contingencies, and confirmation lists.
- **Out of scope**: Full literature reviews, raw experimental data modeling, manuscript writing, or replacing human biosafety/chemical/ethics sign-offs.
- **Scheduler limit**: `bookings.py` searches single- and multi-unit non-preemptive intervals up to `max_nodes=8000`. If the search limit is reached before optimality is proven, it reports `bounded_best` (if a complete schedule was found) or `search_limit` (unresolved) — never falsely claiming infeasibility.
- **Missing or conflicting inputs**: Missing prices/SDS/SD are omitted from calculations and surfaced in `missing_information` + `confirmations`; infeasible hard constraints trigger exact `relaxations` hints and `blocked`/`partial` status.

## Maintenance

Version `2.2.0`.
- `2.2.0`: Anti-truncation 3-split model encoding + front-loaded 6-dimension `answer_1.json` checkpoint; exact pure-stdlib noncentral-t quadrature in `plan_stats.py` (matches `scipy.stats.nct` to 1e-5); `--input` forwarding in `plan_calc.py` provisional safety net; missing-price headroom guidance.
- `2.0.0`: Minimum-makespan branch-and-bound scheduler with multi-unit capacity, critical-path recovery, and failure diagnostics; added `plan_stats.py`; added `bill_parity_warnings`, `max_per_day` checks, and `relaxations` hints; added deterministic 6-dimension rigor audit in `exp_finalize.py`; added reusable control/risk/parameter checklists.
- `1.1.0`: Three-file model split, exclusive calendar booking (`bookings.py`), auxiliary key collision guard.
- `1.0.0`: Initial release with deterministic ledger, locator/quote checker, and draft/finalize safety net.
