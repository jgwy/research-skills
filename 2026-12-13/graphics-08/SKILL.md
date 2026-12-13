---
name: independent-sample-plot
description: "Turn a measurement table and its stated sampling design into an English-captioned figure with independent-unit counts, complete pairing and correctly transformed error bars."
---

# Plot the independent observations

Read the data header, study design and case output requirements. Use Python 3 with NumPy, SciPy and Matplotlib. Run the included entry point:

```sh
python3 /skills/weekly-skill/make_plot.py /input/raw.csv /input/design.json /app/output
```

**Identify the sampling key.** A specimen label sometimes restarts in every lot, location or device. Preserve all identifying columns in their stated order using `unit_columns` (a list of CSV column names). For globally unique sample labels a single `unit_id` column is sufficient. Read IDs as strings. A distinct `pair_columns` list may identify the repeated subject when the measurement-unit labels differ between conditions. A row needs an unambiguous unit, group, value and any declared technical-replicate or pairing ID.

**Apply the supplied eligibility rules.** Structured `include_values` and `exclude_values` map a column to one or more allowed or rejected labels. Common explicit wording about retaining or discarding marked rows is also recognized. Empty and nonfinite measurements cannot contribute; log10 analysis additionally requires positive values. Preserve the inputs. If a case specifies a rule in scientific prose that the program does not understand, express the actual rule in a working copy of the design and apply any remaining explicit filter before running. Do not infer additional exclusions.

**Aggregate and show the design.** Group technical observations within the full independent key and condition. Where the design specifies log10, transform valid readings before aggregating replicates. Complete-case pairing uses only subjects present in every requested condition. The group center and SD, SEM or two-sided Student t confidence limits are calculated from independent-unit summaries; on the log scale, center and both limits are individually transformed back. The caption and figure use the same in-memory statistics. Singletons have no variance-based bar. More specialized intervals or a different error formula require a case-specific calculation.

For machine-readable styling, `artwork` supports `point_color`, `line_color`, `summary_color`, `summary_offset`, `jitter`, `ylabel` and `ylim`. Positive-range checks prevent hiding a data point or endpoint on log axes. Individual markers and pairing lines occupy the data columns; the group summary and error caps are offset for visibility. Follow the required group order, colors, display unit and physical output size where stated.

Read the English caption and numerical summary after the run. The entry produces `figure.svg`, `figure.png` (600 dpi), `caption.txt` and `result.json`. The JSON retains group statistics and the original identifying fields and reasons for excluded incomplete pairs. If a case requires additional nonstandard output fields, fill them from these results and the supplied design; report genuinely unresolved limitations.
