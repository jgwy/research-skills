# Source-bound arithmetic

The standalone command is (scripts/quantity.py INPUT_DIRECTORY CALCULATION.json). A plan answer may attach one or more of the same calculations. Use left-minus-right for differences and left-divided-by-right for ratios. Pick the same scientific quantity in both editions before computing. Keep the exact source evidence in the claims. Never use a number merely because it occurs elsewhere in a paper.

Example schema for two ordinary CSV tables. The file names and columns here illustrate the interface.

```json
{"id":"gap","operation":"difference","output_unit":"nm",
 "left":{"file":"final/values.csv","where":{"parameter":"spacing"},"value_field":"estimate","unit_field":"unit","edition_field":"revision"},
 "right":{"file":"archive/values.csv","where":{"parameter":"spacing"},"value_field":"estimate","unit_field":"unit","edition_field":"revision"}}
```

In plan.json use `"answer":"The current-minus-archived difference is {{gap}} nm."` and place this object in `calculations`. A successful result includes source-relative paths, physical CSV line or original JSON Pointer, record keys, column names, printed values, units and edition locators. For a ratio specify `operation:"ratio"` and optionally `ratio_precision` (significant digits, default 34). A non-terminating division is marked rounded. The sign of a numerical difference is independent of the year a document became available.

- TSV uses tab automatically; for pipe tables set `delimiter:"|", header:false` and use zero-based integer indices (a JSON where key is a stringified index). For a series of named CSV records use `where` with one or more exact matches. Duplicate matching rows require a more precise key.
- JSON uses `value_pointer, unit_pointer, edition_pointer` instead of row fields. Numerical JSON values are read from their original decimal representation.
- If the edition is recorded on another line or in an authoritative manifest, supply `edition_source` using that source's file, where and edition_field (or edition_pointer). To bind an already verified required edition exactly, add `expected_edition` to the operand. When version metadata is missing, the result retains the original path and leaves edition unspecified.
- Common SI prefixes convert exactly before comparison. Unrecognized units are accepted only when both source labels match. Affine or logarithmic source values require a separately justified transformation for ratios. A zero denominator, incompatible dimension or ambiguous row is unresolved. For PDF-only or scanned quantities first check the original printed page and its unit/edition. The executable field selector covers native textual tables and JSON; a manually transcribed source needs explicit page evidence and transcription disclosure.
