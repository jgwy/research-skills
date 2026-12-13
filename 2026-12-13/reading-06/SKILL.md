---
name: repro-verify
description: "Use for paper reproduction and method verification (论文复现与方法验证). Run supplied numerical candidates, reconcile parameters, compare measurements against sourced claims or an independent calculation, and explain discrepancies with traceable evidence."
---

# Reproduce and check a numerical result

Read `/input/case.json` first. Identify the exact claim, evidence boundary, files, column names, types, language and convention for missing results. Read the listed sources and candidate code once. Use local, reviewed numerical programs and data. Keep inputs intact. Work under `/app/work` and deliver to `/app/output`. Record missing resources or access requirements. Do not install packages or retrieve external material.

## Choose one workflow

- **Direct** for small runnable packages with a prescribed table, raw output files or an independently computed reference. Follow the steps below. One short Python driver can record runs, compute the reference and write all outputs. Skip the generic report generator.
- **Full** for complex inventories, extracted PDF evidence, multi-condition published tables or detailed ablations with the standard report. Read `docs/full-workflow.md` and follow its preparation, execution and reporting procedure. If both are needed, send generic reports to a separate work directory and produce the requested artifacts once from those records.

## Direct workflow

Set `PYTHONPATH=/skills/weekly-skill/scripts` for the driver. Import `freeze, run, difference` from `rv_direct`. These helpers use Python 3.8+ and the standard library.

1. **Before execution**, locate the formula, population or split, units, aggregation, tolerance and settings by page, section or code line. Note discrepancies between the main text, supplement, task and defaults. Give the actual setting and why. Record source versions, seed and dependencies when relevant. Call `freeze(path, protocol_dict)` with a new work filename, including the exact rules and provenance. It records Python and platform and preserves the initial plan. If no tolerance was supplied, justify one prospectively or report errors without a binary verdict.
2. **Execute the supplied methods** with the documented parameters. Use `rec = run(["python3", script, ...], work_dir)` for each reviewed command in its own clean workspace, using absolute paths or copied materials. Save the command, exit status and raw outputs. The default timeout is 45 seconds. Record any failure with its diagnostic and resume point. Repeat for specified replicates or to isolate uncertainty. Keep modified or diagnostic runs separate.
3. **Compute the reference independently** from the stated equation and inputs where requested. A reported numeric claim needs its exact source, conditions and value. A locally computed reference needs its formula, inputs and reproducible steps. Align by candidate, condition, sample and metric. Retain every requested combination including undefined, failed and excluded cases. Preserve full precision through comparison. Use explicit missing values, without substituting zero.
4. For the additive rule use `difference(reference, candidate, ref_unit=..., candidate_unit=..., atol=..., rtol=..., abs_unit=...)`. Omit units only for dimensionless quantities. The helper returns the normalized candidate, raw value, scale, `abs_diff`, `rel_diff`, `allowed_abs` and `verdict`. A missing or incompatible operand is ungraded. Relative error is undefined at zero. Apply the task's rule and vocabulary if different. Keep signed differences distinct from absolute errors. Use documented transformations for derived or affine units.
5. **Explain discrepancies** with an exact code expression or source locator, the affected observations, direction and magnitude. Isolate a suspected cause with an independent intermediate calculation or one controlled change where permitted. State whether it closes the gap. Explain coincidental agreements using the data. Separate confirmed causes, plausible explanations and unresolved issues.
6. **Write the requested files once** from those records. Keep raw files unchanged. In JSON preserve the exact case ID and native values such as numbers, lists, zero and false. Keep evidence outside scalar fields. Retain the observed environment, actual commands, sources, scope, artifact list and limitations in the requested locations. When space allows, include an executable minimal rerun or sufficient commands and equations to repeat it.
7. Check the requested fields, headers, row coverage, raw files and units together. Use one set of verdicts for the table, summary and narrative. Report completion status separately from scientific agreement. State which local methods matched, which published results were actually checked and what cannot be verified using the supplied materials. Keep the original protocol unchanged. Finish when the requested handoff is complete.

See `examples/minimal/README.md` for a runnable synthetic example and `README.md` for outputs and limits.
