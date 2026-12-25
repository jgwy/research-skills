---
name: experiment-plan-generator
description: "Required for every 实验方案生成与优化 case (/input/case.json): read this SKILL.md first and run its bundled stdlib scripts; do not solve by hand. 实验方案生成与优化 / experiment plan generation and revision: exact cost/booking/domain ledger, exact noncentral-t power/MDE, 6 scientific dimensions, risk contingencies, honest feasibility, and confirmations."
---

# 实验方案生成与优化 (`experiment-plan-generator` 3.2.0)

**Target: 6–10 requests, <220 s.** Budget: 64 reqs / 900 s / 16,384 tokens per reply (including thinking).
**SPEED RULES (critical):** Do NOT run `ls`/`find`, do NOT read `README.md`, `templates/*`, or `scripts/*.py`. Follow the 5 exact steps below with the exact compact schemas shown, keep every reply small (<= ~120 lines), and **STOP immediately once `errors=0`**. Never write draft/provisional `result.json` stubs.

## Exact 5-Step Fast Path

### 1. Scan & read all inputs (1 turn)
```bash
python3 /skills/weekly-skill/scripts/scan_case.py --input /input --work /app/work
```
Prints `CASE_ID`, `CONTRACT_FIELDS`, instruction, and inlines all short files with locators (`L<n>`, `p<n>`, `sheet!R<n>`). Read any truncated large file directly from `/app/work/extract/`.

### 2. Write `/app/work/plans.json` (1 turn — transcription only, NO mental scheduling!)
Compact schema:
```json
{"currency":"CNY","time_unit":"h",
 "resources":[{"id":"R1","unit":"h","unit_price":100,"status":"bookable","capacity":12,"max_per_day":8,"exclusive":true,"units":1,"windows":[[0,8],[24,32]],"lead_time_days":0,"source":"contract.json:$.resources[0]"}],
 "parameters":[{"name":"dose","unit":"uM","values":[0.1,0.5,2.0],"source":"contract.json:$.params"}],
 "constraints":[{"id":"BUDGET","metric":"total_cost","op":"<=","value":2000,"hard":true},{"id":"DEADLINE","metric":"makespan","op":"<=","value":48,"hard":true},{"id":"CTRL","expr":"n_positive_control_runs >= 1","hard":true}],
 "plans":[{"id":"V1","version":"v1","label":"as submitted","params":{"dose":2.0},"quantities":{"n_independent_batches":3,"n_positive_control_runs":0},"steps":[{"id":"S1","duration":2,"wait":0,"after":[],"labor":2,"uses":[{"resource":"R1","qty":2}]}]}]}
```
Rules:
- Omit `unit_price` for any unquoted item (never invent!).
- Attach `lead_time_days` items only to the first consuming step; put unattended waits in `wait` (releases exclusive instruments unless `"hold_during_wait": true`).
- Encode `V1`, `V2`, `V3` exactly as written, plus one `FINAL` plan fixing domain/control/window/process-match defects (split any step > `max_per_day` or single window into `S2a`, `S2b`, ...).

### 3. Compute ledger & exact noncentral-t power/MDE (1 turn)
```bash
python3 /skills/weekly-skill/scripts/plan_audit.py calc /app/work/plans.json --work /app/work --out /app/output
python3 /skills/weekly-skill/scripts/plan_stats.py paired --n 3 --delta D --sd-diff S --alpha 0.05   # or two-sample / anova / tradeoff / convert
```
(`plan_stats.py` uses exact stdlib Simpson quadrature matching `scipy.stats.nct` to `1e-8`.) Use `exp_dates.py chain` if calendar dates exist. Make at most **1** tiny fix to `FINAL` in `plans.json` if needed, then move straight to Step 4.

### 4. Write `/app/work/core.json` + `/app/work/audit.json` (1–2 turns, compact schemas!)
- **`/app/work/core.json`**:
  ```json
  {"summary":"1 paragraph: FINAL cost/makespan/basis/critical_path, candidate defects fixed, power/MDE, top risk+fallback, blocking confirmations.",
   "status":{"state":"complete|partial|blocked","reason":"exact shortfalls if blocked"},
   "hypotheses":[{"id":"H1","statement":"...","null":"...","direction":"...","test":"matches blocking","source":"file L<n>","quote":"5-20 exact words or silent"}],
   "variables":[{"name":"x","role":"independent|dependent|controlled|confounder","operational_definition":"...","measurement":"...","unit":"...","levels_or_range":"...","source":"..."}],
   "controls":[{"id":"C1","type":"blank|negative|vehicle|process_matched|positive|dose_gradient|ablation","what_it_rules_out":"...","implementation":"real step & count","source":"..."}],
   "steps":[{"id":"S1","action":"...","equipment_or_material":"contract ID","parameters":"...","duration":"...","depends_on":[],"control_runs":"...","source":"..."}],
   "parameters":[{"name":"...","value":0,"unit":"...","allowed_domain":"...","basis":"contract|manual|literature|pilot|inference","out_of_range_action":"...","source":"..."}],
   "resources":[{"item":"ID","spec":"...","qty":"...","status":"...","substitutable":"yes|no","source":"..."}],
   "readouts":[{"readout":"...","method":"...","acceptance_criterion":"quantitative CV/R2/recovery","decision":"...","source":"..."}],
   "statistics_power":{"design":"...","test":"...","n_per_arm":3,"alpha":0.05,"power_or_mde":"verbatim from plan_stats.py","randomization_blinding":"...","source":"plan_stats.py"}}
  ```
- **`/app/work/audit.json`**:
  ```json
  {"revision":[{"version":"v1","issue":"...","quote":"exact text or silent","evidence":"file L<n>","fix_in_final":"...","source":"plan_ledger.md"}],
   "schedule":[{"day":"1","actions":"...","instrument_hours":{"R1":2},"labor_h":2,"waiting_for":"","source":"plan_ledger.md"}],
   "time_cost":{"final_plan_id":"FINAL","total_cost":"from ledger","cost_is_lower_bound":false,"headroom":"...","makespan":"from ledger","makespan_basis":"...","critical_path":"...","relaxations":[]},
   "risks":[{"failure_mode":"...","detection_criterion":"quantitative","consequence":"...","mitigation":"...","stop_loss":"...","fallback":"...","source":"..."}],
   "confirmations":[{"item":"...","type":"safety|ethics|booking|quote|qa","why":"...","owner_role":"...","blocking":true,"source":"..."}],
   "missing_information":[{"item":"...","needed_for":"...","how_to_obtain":"...","source":"..."}],
   "assumptions":[{"assumption":"contract rates/bookings are prospective planning inputs, not live quotes or approvals","impact":"...","source":"case.json"}],
   "uncertainty":[{"item":"...","why":"...","effect":"..."}],
   "contract":{"<every output_contract key>":["<section1>","<section2>"]}}
  ```

### 5. Finalize & STOP immediately (1 turn)
```bash
python3 /skills/weekly-skill/scripts/exp_finalize_v3.py --input /input --work /app/work --out /app/output
```
Fix any `ERROR` (or real missing field) and re-run once. **Once `errors=0`, STOP immediately** with a 3-line summary!

## Hard Rules
- **Zero fabricated facts.** Never invent prices, specs, SDS, IRB approvals, bookings, or feasibility.
- **Missing price = lower bound.** Reserve meaningful headroom (or mark budget conditional on the pending quote — never treat ~5 CNY leftover as covering an unquoted item!).
- **Honest `blocked`/`partial`.** When no full plan satisfies all hard constraints simultaneously, state `blocked`, exact shortfalls, closest executable pilot, and relaxation options with MDE impact.
- **Independent replicates & matched processing.** Repeated wells/readings != replicates; comparator receives every processing step the test arm receives except the tested factor.
