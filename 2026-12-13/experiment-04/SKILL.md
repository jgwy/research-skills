---
name: physical-result-diagnostics
description: "实验结果解释与异常分析. Analyze physical measurement traces and numerical results by batch, reference, channel and independent experimental unit. Use this skill for supplied cases in materials metrology, physical instrumentation or numerical measurement."
---

## Decide whether an observed change can be distinguished from calibration drift

Keep the original samples, unavailable values, instrument limits and timestamps. If distinct standards share a channel, preserve the sample's `reference_id`, optional certificate identifier and measurement unit. An interpolated correction requires the same acquisition context. Reject brackets with a changed nominal value, conflicting certificate identity, saturated endpoint, excessive gap or impossible slope. Separate observed deviations, candidate causes and the evidence needed to tell them apart.

For a paired contrast run `python3 /skills/weekly-skill/scripts/change_budget.py READINGS.csv RULES.json`. Use the same CSV columns as resistance.csv plus `certificate_id` and optional `saturated` (yes or no). The JSON fields are `maximum_gap`, `slope_limit` and `contrasts`. Each contrast supplies an ID, one-based `before_row` and `after_row` (header is row one), an explicitly justified `coverage_factor`, `maximum_absolute_change` and a `source` identifying the decision rule. Use consistent units and independent sample/read noise; the source must explicitly support the paired interpretation. A common additive reference certificate cancels from the difference, and each shared reference reading enters with its net coefficient. Inspect raw and adjusted changes, interval, row weights and verdict. A coverage factor alone does not define a probability statement. Where independence or timing remains uncertain, report the limitation and the next discriminating observation. Never infer a physical failure mode from a threshold flag alone.

## References tied at the recorded clock resolution

When several records share a reference ID and rounded timestamp, the tool retains their source rows and marks only samples using that endpoint unresolved. Other brackets still receive the ordinary correction. Pool replicates only when source documentation establishes a shared physical acquisition and the uncertainty/covariance model. Preserve serial-order ambiguity if the reported time is quantized.

# Analyze physical measurement traces and numerical results by batch, reference, channel and independent experimental unit

Read the case instruction, domain and output contract first. This workflow covers materials characterization, physical measurements, instrument calibration and numerical experiments. For any portion outside these domains, retain evidence and report it as outside the scope of this measurement workflow.

## Read the actual sources

Set `S=/skills/weekly-skill` (or the installed directory containing this file) in the shell running each command. Run `python3 "$S/scripts/exp_prepare.py"` to create the initial contract-shaped draft, source inventory and extracted tables. Open /app/work/inventory.md and read all relevant case instructions, workbooks, resource contracts, price/booking terms, numerical-method notes and referenced materials. Where an extractor flags missing data, inspect the original or document the gap. Run `python3 "$S/scripts/exp_find.py" --help` for lookup and page selection. Each numeric input needs a file, table cell, record, page or quoted line. Separate supplied measurements, contract bounds, derived quantities and proposed future observations.

## Method

1. Inventory the original data, material/sample key, channel, units, batch, file/row locators, references, instrument limits and numerical-analysis settings. For many traces summarize each physical specimen before aggregating; preserve replicates, and report unjoined specimens. A source workbook and an exported trace can represent the same specimen. For numerical experiments keep train/test folds paired across algorithms.
2. Profile numerical or tabular data first. Use the bundled data_profile.py table, traces, compare or spec modes (see its --help). Preserve the original raw curves and identify features with units: peak, slope over a stated region, integrated area, residuals or per-fold difference as appropriate. Document axis calibration and original sampling for digitized curves.
3. For suspected additive drift, normalize reference and sample observations to the example CSV columns. Retain a mapping from each normalized row to source file and original row. The calculator interpolates observed reference bias between neighboring standard measurements from the same batch, channel and unit. Match the reference standard and instrument mode before invoking it. Never extrapolate, or impute a reference for an uncalibrated channel. Apply only to observables with an additive bias model; multiplicative gain changes require an independent standard/fit. State what the correction assumes.
4. For each flagged result include raw and corrected values, residual relative to the case threshold, direction and magnitude, evidence, an alternative explanation, and a discriminating follow-up measurement. Separately record missing controls, censoring/saturation and too few independent units. A flag suggests a check; claim a cause only with controls that identify it. Where no reference exists, give source-grounded uncorrected analysis.



## Resolve drift from the reference series before interpreting specimen anomalies

Set the maximum interpolation span in minutes and absolute drift rate in reading units per minute from the case policy, reference characterization or acquisition log. Keep reference identifiers, time, nominal value, channel and unit. This tool propagates the certificate uncertainty shared by both bracketing reference measurements only once. Independent sample and reference reading uncertainties enter in quadrature, with interpolation weights on the two reference terms. Abrupt reference changes, outside-range samples, broad gaps and conflicting certificate values receive separate flags. Nonlinear drift, sample preparation uncertainty and correlated read noise require additional evidence. The example uses a 12-minute span and a 0.03 ohm/minute limit.

Run the original, shareable synthetic example with `python3 "$S/scripts/reference_uncertainty.py" "$S/resistance.csv" 12 0.03`. Replace the example path with the source-mapped case model for an actual run.

## Invocation and output

Python 3 standard library is sufficient for the specialist tool. From the installed skill directory, run `python3 scripts/drift.py example.csv`. This is a synthetic interface example; its expected output includes bracketing bias 0.2 mm and corrected sample 11.8 mm. For a real case, create the input file from the case sources under /app/work and run `python3 "$S/scripts/drift.py" /app/work/measurement.csv > /app/work/measurement-ledger.json`. Use numbers in one unit system, and keep row-level source locators with the delivered ledger. If a required input or model assumption is unavailable, complete the remaining measurements and explain the gap and its impact.

Fill /app/output/result.json with the original case_id, every actual output_contract field, the decision in the requested language, evidence locators, a status and remaining uncertainty. Attach the actual model or source-mapped table, derived ledger and concise analysis to /app/output when they substantiate the result. Reconcile every reported number with the ledger. Preserve baselines and case IDs in comparisons; cite where a candidate changed. Mark prospective results as predictions.
