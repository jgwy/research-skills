---
name: measurement-precision-design
description: "实验参数优化建议. Select bounded settings for physical instrumentation or numerical experiments using finite domains and explicit timing and uncertainty assumptions. Use this skill for supplied cases in materials metrology, physical instrumentation or numerical measurement."
---

## From historical settings to a bounded recommendation

Read the current case and make a response ledger before ranking settings. For a finite measured history, supply `parameters` as a list of objects with `name` and `values`; set `search.parameters` to those column names, `response_table` to the CSV path, and `response_column` to the quantity of interest. Use `objective` = maximize or minimize. For repeated sensor readings set `independent_id` to the remount or physically independent item column. The default `aggregation` is mean; median can be requested. The calculator summarizes technical readings within a unit first and gives equal weight to each distinct unit. When identifiers are unavailable, report that the aggregation is over records of unknown independence.

Run `python3 /skills/weekly-skill/scripts/plan_calc.py --model /app/work/model.json`. For a second hard endpoint supply `extra_responses` with column, op and value. Missing secondary measurements preclude a recommendation requiring that endpoint. Inspect the selected source row numbers, counts, spread, exclusion reasons and unobserved settings. The default search ranks measured settings; if a model is scientifically justified, explicitly select `response_model` as linear or nearest and identify extrapolated proposals. Set `cost_budget` and `cost_expr` only when the case supports them. Cite the threshold and the source of each actual cost. Preserve unrounded values until making the decision.

## Unequal independent-group repeat counts

Enter the raw, unpadded observed groups. The pilot estimates pooled within-group mean square with N–g residual degrees of freedom and size-weighted between-group mean square. The effective count (N − Σnᵢ²/N)/(g−1) separates their variance contributions for the one-way random-intercept model. State whether independent, comparable groups and common within-group variance are plausible. Design recommendations remain prospective.

# Select bounded settings for physical instrumentation or numerical experiments using finite domains and explicit timing and uncertainty assumptions

Read the case instruction, domain and output contract first. This workflow covers materials characterization, physical measurements, instrument calibration and numerical experiments. For any portion outside these domains, retain evidence and report it as outside the scope of this measurement workflow.

## Read the actual sources

Set `S=/skills/weekly-skill` (or the installed directory containing this file) in the shell running each command. Run `python3 "$S/scripts/exp_prepare.py"` to create the initial contract-shaped draft, source inventory and extracted tables. Open /app/work/inventory.md and read all relevant case instructions, workbooks, resource contracts, price/booking terms, numerical-method notes and referenced materials. Where an extractor flags missing data, inspect the original or document the gap. Run `python3 "$S/scripts/exp_find.py" --help` for lookup and page selection. Each numeric input needs a file, table cell, record, page or quoted line. Separate supplied measurements, contract bounds, derived quantities and proposed future observations.

## Method

1. Identify the response, objective direction, hard safety/instrument limits, approved discrete levels, versioned baseline, validation design and the unit of replication. Compile a source locator for each bound and rate. Use response measurements only at observed settings; a predicted response requires a supplied model and a stated validation plan.
2. Where precision determines the choice, encode each authorized setting with its measured or specified repeatability SD and allowed independent sample counts. All uncertainty components must be standard uncertainties in the response unit. Convert an expanded uncertainty only with its supplied coverage factor. The algorithm evaluates u = sqrt(shared_u² + repeatability_sd²/n), preserving common calibration error as n increases. Apply this model only to independent repeatability plus an uncorrelated shared contribution; document additional correlations separately.
3. Run the finite grid. Report the least-time feasible setting, its uncertainty margin, and each relevant failed boundary. Use fitted or measured quantities for a point estimate and separately marked plausible bounds for sensitivity. If the source defines an accuracy, bias, convergence or monetary objective instead, use the supplied bounded parameter ledger and its objective; do not convert that objective into an invented precision threshold.
4. Keep units and raw evidence, list competing feasible points and the reason for the choice. Describe one held-out confirmatory numerical case or independent reference standard, its stopping rule and the observation that would reverse the choice.

For a case with finite parameter levels, cost terms and several plans, copy templates/model.template.json to /app/work/model.json and replace its illustrative rows with actual records. Invoke python3 "$S/scripts/plan_calc.py" --model /app/work/model.json and use its constraint ledger, finite candidate comparison and model/source data alongside the specialist result.

## Choose independent remounts and repeat readings separately

Use a measured pilot with several genuinely independent specimens or remounts and several reads per group. Calculate pooled within-group variance, then estimate between-group variance from group mean variance minus the within component divided by group size. The prospective variance of the mean is shared_u² + between_var/n + within_var/(n*k). Supply the actual calibration uncertainty, time per remount/read, admissible counts and target in matching units. Inspect plausible changes in the between-unit term on a small pilot. A negative estimated component is truncated and explicitly flagged. Additional scans of one mounted specimen only reduce the within component. The example selects eight independent remounts and one read each.

Run the original, shareable synthetic example with `python3 "$S/scripts/nested_precision.py" "$S/interferometer.json"`. Replace the example path with the source-mapped case model for an actual run.

## Invocation and output

Python 3 standard library is sufficient for the specialist tool. From the installed skill directory, run `python3 scripts/precision.py example.json`. This is a synthetic interface example; its expected output includes four units fit in 22 minutes with standard uncertainty approximately 0.5831; one unit misses the target. For a real case, create the input file from the case sources under /app/work and run `python3 "$S/scripts/precision.py" /app/work/measurement.json > /app/work/measurement-ledger.json`. Use numbers in one unit system, and keep row-level source locators with the delivered ledger. If a required input or model assumption is unavailable, complete the remaining measurements and explain the gap and its impact.

Fill /app/output/result.json with the original case_id, every actual output_contract field, the decision in the requested language, evidence locators, a status and remaining uncertainty. Attach the actual model or source-mapped table, derived ledger and concise analysis to /app/output when they substantiate the result. Reconcile every reported number with the ledger. Preserve baselines and case IDs in comparisons; cite where a candidate changed. Mark prospective results as predictions.
