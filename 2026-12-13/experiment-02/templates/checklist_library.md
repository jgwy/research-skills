# Check library for versioned feasibility review (reusable; generic, not tied to any case)

Each check: ID, what to compare, the decision rule, and where the judgement must come from (basis type).
Basis types: PLAN (the version text), SOURCE (paper / method / SOP), CONTRACT (resource, price, booking, budget,
window, parameter domain), STOCK (inventory / materials list), STAFF, RULE (safety / ethics / facility rule),
CALC (calc.py line). A check whose plan side is silent is `not_stated`, never `pass`.

## 1 hypothesis_variables
- HV1 Question is testable: one stated outcome, a comparison, a success criterion with a number. Silent criterion -> not_stated.
- HV2 Independent variables and their levels are listed; every level lies in the finite domain (CONTRACT/SOURCE). Out of domain -> fail (parameter_range).
- HV3 Fixed conditions that the source holds constant (temperature, time, dose, rate, solvent, loading) are stated or inherited.
- HV4 Delta versions: the change keeps the original comparison valid (a shortened readout or new endpoint changes the criterion: restate it).

## 2 controls
- CT1 Negative / baseline / vehicle control present and matched to the treatment matrix (same solvent, same concentration of carrier).
- CT2 Positive or reference control where the source uses one, or where a null result must be distinguishable from a failed run.
- CT3 Replication: unit of replication (well, cell, sample, run, batch) vs independent repeats; minimum count required by a rule or the source.
- CT4 Blanks, internal standards, calibration standards for the readout instrument (stock + lead time).

## 3 equipment_materials
- EM1 Every instrument the version names: exists, status (available / maintenance until date / not available), rating or range covers the
  plan's setting (temperature, pressure, wavelength, channels, volume). State: available / outsource / purchase / unavailable.
- EM2 Every consumable and reagent: in stock (quantity vs need from CALC), lot expiry vs date of use, purchase unit, price, lead time.
- EM3 Substitutes: only those the inputs name; a substitute is a condition with its own check.
- EM4 Staff: qualification required by a rule for the step; hours available vs hours needed (CALC).

## 4 time_cost
- TC1 Dated critical path: order/approval/delivery dates -> preparation -> runs -> readout turnaround -> analysis; compare the end date with
  the window end (CALC with wd()/days_between). Calendar vs working days explicit.
- TC2 Device occupancy: hours or channel-hours needed vs bookable capacity; parallel units (channels, slots, shelves) vs items per batch ->
  number of sequential batches (ceil) -> total duration.
- TC3 Cost: every priced line qty x unit price (CALC) incl. purchases forced by expiry/stock; total vs budget with margin. Unpriced items
  listed in missing_information; a total built on an assumed quantity is a condition, not a blocker.

If the calendar has separate windows, use these three checks together.

1. For every uninterrupted stage, intersect all required availability windows, then subtract setup, control checks and cleanup. A positive daily balance can conceal a missed individual slot.
2. Round chargeable quantities independently where the contract specifies a restart, pack, lot or minimum fee. Subtract stock only if usable on the date of consumption. Keep the actual occupancy in the calendar.
3. Identify the smallest change that alters the choice, such as a delayed start or expiring lot. State whether the change comes from the supplied terms or is an illustrative sensitivity scenario. Preserve the original readout and controls.

## 5 parameter_range
- PR1 Each set value vs the finite domain (contract) and vs the source's validated range; nearest allowed value when outside.
- PR2 Safety ratios: pressure, fill level or temperature as fractions of rated maxima (RULE + instrument rating), scaled with the change (CALC).
- PR3 Tolerances: stated or source-based; none stated -> not_stated with what would settle it.

## 6 risk_exception
- RE1 For each likely failure (instrument down, lot variation, sample shortfall, out-of-range parameter, failed control, late delivery):
  detection signal, stop rule, fallback (degraded path or listed alternative), and who decides (hand-off to a person).
- RE2 Known side reactions / artefacts from the source at the planned setting (e.g. a reported loss at a higher temperature).

## 7 ethics_safety
- ES1 Human material, animals, personal data: which approval, its date vs date of need, consent, storage (RULE + register).
- ES2 Hazardous reagents, pressure, air-sensitive or toxic materials / radiation / high temperature: the rule, the SOP or risk assessment needed, sign-off
  role, lead time (working days) folded into TC1.
- ES3 Waste and containment level for the material.

## Verdict rules
- Classify each failing check: protocol_edit, purchase (with arrival date), booking/reschedule, substitute (named in inputs), training,
  approval (with decision date). All failures fixable inside the window -> conditionally_feasible, each condition = what + who + by when.
- Blocker = no action allowed by the inputs fixes it inside the window (decision or delivery after the window end, capacity that cannot
  fit even when batched, a rule violation the version requires, budget exceeded by unavoidable stated items). Give why_unresolvable
  and the smallest change that would unblock it.
- A delta version inherits the previous version's unchanged items and blockers; list inherited blockers again.
