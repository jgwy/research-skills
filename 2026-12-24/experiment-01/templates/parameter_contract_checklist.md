# Parameter, Booking & Contract Verification Checklist (Reusable)

Use this before finalizing `model_final.json` and `answer_1.json`.

## 1. Finite Parameter Domains & Units
- Every parameter stays inside its contract `values` list or `[min, max]` with `step`.
- A value inside the domain without literature/pilot support is labeled **unsupported-in-source** (not "out-of-domain").
- Every conversion (`d -> h`, `mg/L -> uM`, `mL -> L`) states the exact factor (compute with `plan_stats.py convert`).
- Every parameter specifies `basis` (`contract`, `manual`, `literature`, `pilot`, or `inference`) and `out_of_range_action`.

## 2. Exclusive Resource & Operator Calendars
- Separate **purchased quantity** (e.g., 10 h billed) from **calendar availability** (`windows: [[start, end], ...]`).
- Set `exclusive: true` on single instruments/operators; set `units: K` when `K` identical units share one pool.
- Distinguish **step duration** (occupies instrument) from **unattended wait** (releases instrument unless `hold_during_wait: true`).
- Respect `lead_time_days` on the **first step that consumes the item** (never on an earlier unrelated step).
- Respect `max_per_day` and `finish_by` when stated.

## 3. Bill-of-Materials Parity Across Candidate Versions
- Price V1, V2, V3, and FINAL on the **same bill of materials** (consumables, instrument hours, setup/teardown, QC/blank/positive controls, operator labor, fixed shipping/disposal fees).
- Check `plan_calc.py` `bill_parity_warnings`: if V1 omits labor or controls that V2 includes, explicitly note the omission and quantify the true apples-to-apples cost.
- Never silently estimate a missing price — omit `unit_price`, flag `incomplete cost`, and list in `missing_information`.

## 4. Power & Sample-Size Justification
- Match the statistical test to the design blocking (independent two-sample vs paired-batch vs multi-arm Bonferroni).
- Run `plan_stats.py` to compute either required `n` for target effect/power, OR the **minimum detectable effect (MDE)** under a budget/time-capped `n`.
- Never claim high power when `n = 2` or `3` without reporting the resulting large MDE!
