---
name: experiment-plan-generator
description: "Required for every 实验方案生成与优化 case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. 实验方案生成与优化 / experiment plan generation and revision: source-grounded executable plan with testable hypotheses, variables, confounder-matched controls, minimum-makespan exclusive-resource scheduling, cost/time ledger, power/MDE stats, parameter domains, risk stop-loss/fallbacks, exceptions, and confirmations."
---

# 实验方案生成与优化 (experiment plan generation and revision), v2.2.0

**Start here.** Execute the steps below using `/skills/weekly-skill/scripts/`. Do not hand-calculate totals, schedules, or power. Do not read script source files or `README.md`.

What this adds:
1. Deterministic cost, bill-parity, finite-domain, capacity, `max_per_day`, and `relaxations` ledger (`plan_calc.py`).
2. Minimum-makespan joint-booking scheduler (`bookings.py`) for exclusive and multi-unit resources (`windows`, `units`, `hold_during_wait`, `lead_time_days`, `not_before`, `finish_by`, critical-path recovery, failure diagnostics).
3. Exact stdlib noncentral-t power / sample-size / MDE & unit-conversion helper (`plan_stats.py`).
4. Verifier & 6-dimension rigor auditor (`exp_finalize.py`) + reusable checklists in `/skills/weekly-skill/templates/`.

## Anti-truncation & speed rules (CRITICAL — 16,384 tok/reply INCLUDING hidden thinking!)

- Budget: **64 model requests, 900 s, 16,384 tokens/reply (thinking + output)**. Exceeding 16,384 tokens in ONE reply ends the run IMMEDIATELY with no further output!
- **One small file per reply (<= 110 lines, NEVER combine transcription + planning in one reply!).** Think briefly — never compute totals, schedules, or power in your head; let Python compute and print them.
- Target: **14–22 requests, 300–550 s.** Run `date -u` in step 1 and after `plan_calc.py`. If **> 6 min** have passed after `FINAL` ledger, skip optional tweaks and write `answer_1.json` + finalize immediately.
- Do not use subagents, web search, or external APIs unless the case explicitly provides an endpoint. Work in `/app/work`; outputs go to `/app/output`.

## Workflow (follow in order — one small decision per reply)

### Step 1 — Inventory & read (2 calls)
```bash
date -u && python3 /skills/weekly-skill/scripts/exp_prepare.py --input /input --work /app/work --out /app/output && ls -1 /app/work/extract/
```
Next call: batch-read ALL short extracts (`cat /app/work/extract/*.txt`). For long PDFs only, use `python3 /skills/weekly-skill/scripts/exp_find.py "term1|term2" --file <name>` and `--page <name> <N>`. Note exact locators (`file.md L<n>`, `file.csv L<n>`, `file.json:$.path`, `paper.pdf p<n>`).

### Step 2 — Encode model in 3 SMALL separate replies (NEVER merge!)
Template: `/skills/weekly-skill/templates/model.template.json` (`plan_calc.py` auto-merges `model_*.json`).

- **2a. `/app/work/model.json`** — `currency`, `time_unit`, `labor_unit`, `resources`, `parameters`, `constraints` **ONLY (empty `"plans": []`, NO design thinking in this reply!)**:
  - **Exclusive / windowed resources**: `"exclusive": true`, `"windows": [[start, end], ...]` in the common `time_unit`, optional `"units": K` for `K` identical pooled units, optional `"max_per_day": M`.
  - **Missing prices**: omit `unit_price` (never invent!) and log to `missing_information`; when any price is missing, note that total cost is a lower bound and keep conservative headroom (or mark budget feasibility conditional on the pending quote).
  - **Required controls/replicates**: encode as `constraints` using `expr` on `quantities` (e.g. `"n_positive_control_runs >= 1"`, `"n_independent_batches >= 3"`). Do NOT put quantity names inside `parameters`.
- **2b. `/app/work/model_candidates.json`** — `{"plans": [V1, V2, V3]}` transcribed **strictly as written** (no fixes yet!). Attach `lead_time_days` resources only to the **first step that consumes them**. Unattended incubation/turnaround goes in `wait` (releases exclusive instruments unless `"hold_during_wait": true`).
  - Run immediately: `python3 /skills/weekly-skill/scripts/plan_calc.py`.
- **2c. `/app/work/model_final.json`** — `{"plans": [FINAL]}` (`id: "FINAL"`, `version: "final"`):
  - Fix every ledger/scientific defect: clamp out-of-domain parameters to nearest allowed values; add every required control (blank, negative, vehicle/mock, process-matched comparator, positive/reference, ablation arms) as **real costed & scheduled runs**; match all processing steps between test arm and comparator except the tested factor; use **independent units** (batches/lots/passages/seeds).
  - **If a step exceeds `max_per_day` or a single window**, split it into per-day/per-load steps (`S3a`, `S3b`, `S3c`) immediately instead of retrying a merged step.
  - If NO full plan satisfies every hard constraint (deadline + stockout + missing price + sample size), encode the closest executable reduced/pilot plan AND keep exact shortfalls from `plan_calc.py` `relaxations` (honest `status.state = "blocked"` or `"partial"`!).

### Step 3 — Compute ledger, power/MDE & dates (1 call)
```bash
date -u && python3 /skills/weekly-skill/scripts/plan_calc.py
python3 /skills/weekly-skill/scripts/plan_stats.py two-sample --n N --sd S --alpha 0.05 --power 0.80   # or paired / anova / tradeoff / convert
```
Use `exp_dates.py chain <YYYY-MM-DD> "order:+0wd" "deliver:+3wd" ... --end <YYYY-MM-DD>` if calendar dates are given.
**At most ONE small tweak to `model_final.json`**, then move straight to Step 4 even if `FINAL` is `conditional` or `blocked`.

### Step 4 — Write `answer_1.json` (ALL 6 dimensions + contract-critical fields FIRST!) & finalize immediately
Keep concise (~100–140 lines, zero fluff) so it never hits the 16k token cap:
- `summary` (1 crisp paragraph: FINAL cost, makespan, `makespan_basis`, `critical_path`, key candidate defects fixed, power/MDE note, top risk+fallback, blocking confirmations)
- `status` (`complete` / `partial` / `blocked` + honest reason)
- `hypotheses` (testable H1 + `null` + `direction` + `test` matching blocking)
- `variables` (roles: `independent`, `dependent`, `controlled`, `confounder`; operational def, measurement, unit, domain)
- `controls` (>= 2 distinct types derived from confounders; each with `what_it_rules_out` and matching run in `steps`)
- `steps` (bound to contract equipment, parameters, durations, dependencies, control counts)
- `parameters` (value, unit, `allowed_domain`, `basis`, explicit `out_of_range_action`)
- `resources` (contract ID, spec, qty, status, `substitutable`)
- `readouts` (method, quantitative acceptance criterion, repeat/decision rule)
- `risks` (scientific + scheduling; EVERY entry has `failure_mode`, quantitative `detection_criterion`, `consequence`, `mitigation`, `stop_loss`, `fallback`)
- `confirmations` (safety/SDS, ethics/IRB, vendor quotes, live bookings, expert/QA; EVERY entry has `type`, `why`, `owner_role`, `blocking`: true/false)
- `missing_information` (missing price/SDS/SD/spec + `needed_for` + `how_to_obtain`)
- `contract` (explicit map of EVERY `output_contract` key in `case.json` to sections!)

Run immediately as a 6/6 safety checkpoint:
```bash
python3 /skills/weekly-skill/scripts/exp_finalize.py --profile generate --work /app/work --out /app/output
```

### Step 5 — Write `answer_2.json` (depth upgrade) & finalize
- `revision` (EVERY candidate v1/v2/v3 defect: domain, budget, deadline, window overlap, `max_per_day`, bill-parity omission, missing control, unmatched processing, pseudoreplication, fabricated price; exact `quote` or `"silent"`, `evidence`, `fix_in_final`, `source`)
- `statistics_power` (`design`, `test`, `n_per_arm`, `alpha`, `power_or_mde` from `plan_stats.py`, `randomization_blinding`)
- `schedule` (day-by-day rows from `plan_ledger.md` respecting lead times, windows, `max_per_day`, `waiting_for`)
- `time_cost` (`final_plan_id`, `total_cost`, `makespan`, `makespan_basis`, `critical_path`, `ledger`: `"plan_ledger.md"`, `relaxations` if any)
- `basis` (key choices with `source`/`computed`/`inference` + verbatim `quote` where applicable)
- `assumptions` (prospective contract disclaimer: rates/bookings are planning inputs, not live quotes or safety approvals)
- `uncertainty` (untested domain settings, power/MDE limits, missing scaling constants, extrapolation limits)
- `change_log`

Run:
```bash
python3 /skills/weekly-skill/scripts/exp_finalize.py --profile generate --work /app/work --out /app/output
```

### Step 6 — Quick audit & done
Check `ERROR`, `WARN`, `six_dimension_audit`, `quotes_verbatim`, and `result.json` size (`<= 90 KB`). Make at most 1 small fix pass for any genuine `ERROR` or missing contract field; skip `--render` unless > 120 s remain. End with a 3-line summary.

## Non-negotiable rules
- **Zero fabricated facts.** Never invent prices, specs, SDS, IRB approvals, bookings, or feasibility.
- **Silent != satisfied.** Missing control, missing replicate count, or omitted labor/control line is flagged explicitly.
- **In-domain != source-supported.** Separate domain violations from unsupported in-domain choices.
- **Exact `case_id` & `output_contract`.** Every field present and non-empty in `/app/output/result.json` (`<= 90 KB`).
