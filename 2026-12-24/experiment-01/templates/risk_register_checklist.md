# Risk Register & Exception Contingency Checklist (Reusable)

Every risk item must include **all six fields**: `failure_mode`, `detection_criterion` (quantitative trigger), `consequence`, `mitigation`, `stop_loss`, and `fallback`.

| Domain | Typical failure modes | Example quantitative detection criterion | Stop-loss & fallback |
|---|---|---|---|
| Wet-lab / Bioassay | No signal, cytotoxicity/viability drop, contamination, plate-edge drift, high CV | Positive control < 3x blank SD; viability < 70%; replicate CV > 15% | Stop after 1 failed pilot run; switch to backup dose/assay or lower exposure |
| Materials synthesis | Phase impurity, thermal runaway, furnace drift, precursor hygroscopicity, cracking | XRD target peak ratio < threshold; weight loss outside tolerance; T drift > +/-5 C | Abort ramp; hold/cool safely; fall back to lower temperature in allowed domain |
| Analytical chemistry | Matrix suppression, carryover, column degradation, calibration R2 drop, IS drift | Blank > 10% LLOQ; CC R2 < 0.99; recovery outside 80-120%; IS CV > 15% | Halt injection queue; run blank/rinse or swap reserve column; switch to dilution/matrix-matched curve |
| Computational / ML | Divergence/NaN, OOM, seed variance, wall-clock overrun, data leakage | Loss NaN or > 2x baseline; peak VRAM > 95%; seed SD > effect delta | Kill job at early checkpoint; reduce batch/precision; drop secondary ablation arm |
| Resource / Scheduling | Reagent stockout, equipment booking canceled, lead-time slip, operator sick day | Stock < required qty; booking confirmation absent by T-1 d | Trigger pre-specified substitute (if marked substitutable) or drop lowest-priority condition to preserve controls |

## Mandatory exception states

- **Missing input** (no unit price, missing SDS, missing SD for power calc, unstated booking hours): never invent silently -> log in `missing_information` + add a `confirmation` item (`blocking: true/false`, `owner_role`).
- **Conflicting constraints** (budget < minimum costed controls, deadline < critical path + lead time, sample size exceeds window): mark `status.state = "blocked"` (or `"partial"` if a reduced pilot fits), report the exact numerical gap from `plan_calc.py` `relaxations`, and provide 2+ concrete relaxation options (e.g. +budget, -arms, +days, substitute unit) with impact on MDE/conclusions.
- **Unconfirmed approvals**: vendor quotes, booking slots, biosafety/chemical SDS, ethics/IRB, and human expert sign-offs stay in `confirmations` and are never written as completed facts.
