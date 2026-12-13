---
name: electrochemical-cycling-figures
description: "Create measured charge/discharge, capacity retention and cycling efficiency artwork directly from a cycler CSV and the case JSON configuration."
---

# Battery cycling figure

Read the supplied CSV header, units, several rows before and after a step transition, and the JSON plotting requirements. Identify the cell, cycle, branch, capacity counter, baseline cycle, mass and denominator before plotting. Check any target width, selected cycles and output contract.

Use the supplied CSV and requirements file directly first. The loader also understands explicit phase mappings, named capacity blocks, terminal-status fields, acquisition sequence keys, and nested figure settings. It emits a cycle_metrics table and quality_notes alongside the editable SVG. Check the receipt and address a concrete unmatched column or ambiguous unit with a metadata mapping only if needed.

Run:
```sh
python3 /skills/weekly-skill/plot_cycles.py RAW.csv REQUIREMENTS.json OUTPUT_DIR
```

This entry transforms raw rows, then uses the shared cycling renderer to produce an editable figure.svg and result.json. Python 3 and Matplotlib are required. It supports common English and Chinese column names and explicit columns maps keyed by cell, cycle, branch, step_id, voltage, capacity, charge_capacity, discharge_capacity, current, time, and complete. step_map maps source step labels to charge/discharge/rest. If the instrument supplies only current sign, set positive_current_branch according to the case. Source acquisition order is preserved. Define capacity_mode as branch (already cumulative within cycle branch), step (resets at each named step, accumulate across steps), lifetime (subtract the observed start counter for the cycle branch), incremental (sum measured increments) or integrate_current. Define step_id when two successive same-branch steps reset their counters. In lifetime mode the branch's first reading must represent its baseline. For a continuously carried register sampled only after the first increment, use the previous absolute register/baseline explicitly before plotting. Integration uses trapezoids over monotone neighboring times within the same step. Missing intervals in a derived integral or incremental counter make the affected endpoint incomplete.

Set capacity_unit, voltage_unit, current_unit and time_unit if the header does not give them. Declare capacity_basis as specific or absolute. active_mass can be {value,unit}, a per-cell mapping, or an explicit active_mass_mg / active_mass_g. Conversion supports Ah, mAh, µAh, mAh/g and Ah/kg, and never substitutes total electrode mass for active material. Set capacity_convention=magnitude only for a signed counter whose magnitude is appropriate. Use target_cycles or profile_cycles for selected voltage profiles, reference_cycle or reference_cycles for each cell's baseline, retention_branch or retention_capacity_type for charge/discharge, performance_branch and ce_convention (charge/discharge or discharge/charge). Set width_mm and optionally height_mm; panels may include profiles, performance, efficiency and retention. Known incomplete branches remain visible as measured profile segments while their terminal ratios stay blank. Inspect the result ledger against the actual source branch endpoints, counts, masses, windows and units.

If the case uses different field names or nested conventions, make a faithful case-specific adapter in the workspace or a copy of the supplied JSON with explicit mappings. Map every requested field, including the selected capacity branch and type, baseline and efficiency direction, to the supplied meaning. If a required parameter is absent, identify the affected metric as unresolved. Use the original CSV, retain its reference and document any configuration aliasing. Add the exact fields and companion files declared in the runtime output_contract after verification. Ensure the requested SVG includes the appropriate panels with legible units and missing points remain gaps. Provide a PNG only if requested.


## Block and missing-row accounting

When a named cumulative counter resets at nonzero block offsets, select capacity_mode=step and counter_origin=first_sample. The source's declared reset-and-subtract convention is also recognized. A continued block contributes only its added charge, and subsequent blocks inherit the earlier increments within that specific cell/cycle/direction. Distinguish an absent branch from an interrupted one. A missing voltage leaves a gap in the profile while its valid running charge still contributes to the endpoint. The branch is complete only after its required block-terminal statuses; a valid interrupted portion can be plotted and recorded as partial. Efficiency and retention retain their own explicitly supplied numerators, denominator and reference cycle. Keep captions and output units consistent with those computations.
