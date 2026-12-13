# Optional source-bound ledger

Use this companion for a numeric column containing inequalities or bare nondetect tokens. It uses the same input table, original field names, identity key and column rules as the main cleaner. Set the documented `unit_to` and multiplicative `unit_map`, and supply `unit_column` or the dictionary's `source_unit` as appropriate. If the source uses additional names for nondetection, declare `nondetect_tokens` on the measurement column.

```bash
python3 /skills/weekly-skill/scripts/source_bounds.py --data INPUT --rules RULES.json --field MEASUREMENT --out /app/output/tables/reporting_bounds.csv
```

For each qualified input row this file preserves the original token, source key, source operator and unit, resolved operator and threshold, target unit and resolution status. A bare nondetect or a conflict between inline and separate units has no numerical bound. Distinct strict and inclusive reporting thresholds remain separate even at the same key and numeric limit. Use the ledger's resolved columns for the corresponding qualified observations in the requested release. The measured value remains empty. Where a downstream table requires one row per observation, reconcile multiple bounds using the actual scientific identity and source policy. This companion supports multiplicative conversions. Apply offset or nonlinear calibrations through the study's own transformation step.
