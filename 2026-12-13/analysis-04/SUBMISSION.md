# Reconciling a data file and a database before drawing a conclusion

## The task

A laboratory export can omit a duplicated measurement or disagree with the database for only one field. Counting rows alone can conceal either problem and send the wrong records into the analysis.

## Using the work

Open the supplied CSV and SQLite database with `python3 scripts/da.py start`. After mapping the columns and preserving text identifiers, run the `reconcile` command. Its unmatched-record table identifies the side and original row for each difference. If the work order explicitly calls for jointly confirmed observations, use `--write-common` and carry that table into profiling, figures and the report. Where the case gives an authoritative source, use the stated precedence. Agreement covers the fields selected for comparison.

## Observed effect

On a held-out case with a different database schema, the published workflow scored 38.0/40 and the general agent 35.75/40 under blind results review. All evaluated arms completed this case, so the comparison reflects delivered outputs. On another development case the scores were 37.75 and 38.0 respectively. The December platform score was 71.33/100. [Platform result 146198](https://play.bohrium.com/api/attempts/146198)

## Reconciliation across measurement units

To compare numeric physical quantities, declare a JSON file of units and pass `reconcile --units RULES.json --map "left_field=right_field" --write-common`. Key each quantity rule by its first-source mapped field, with `unit_to`, `unit_map` (positive factors to the target), and optional `a_unit_column`, `b_unit_column`, `a_unit`, `b_unit`. Inline source units are supported. Keep identifier columns under `--text-cols`. Inspect the unmatched records and per-side unresolved counts. Use the `*_confirmed.csv` projection for downstream work: its measurement values are in declared units, and the sibling matched-rows ledger locates both source occurrences. The legacy `*_common.csv` preserves the first source’s full records, including fields outside the comparison.

An exchange projection of the 19 published mercury pressure observations included five intentionally wrong unit labels plus eight numerically equivalent conversions. The earlier workflow falsely confirmed the five wrong labels while rejecting all eight valid conversions. The unit-aware workflow excluded the five wrong labels, retained all 14 truly confirmed observations and used this 14-row projection to generate the figure. These measurements are from a matched practical exercise; the revised release has no official score.
