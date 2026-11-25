# Minimal example (synthetic, invented paper; not a test case)

Inputs in `input/`: `case.json`, `target-fields.json` (5 fields), `material.json` (4 units: abstract, methods,
one table, discussion). `answers_example.json` is what the agent writes after reading the units.

```bash
S=/skills/weekly-skill/scripts            # or the local path of this skill's scripts/
export FX_INPUT=$PWD/input FX_WORK=/tmp/fx-demo/work FX_OUT=/tmp/fx-demo/out
python3 $S/fx_prepare.py                  # index + placeholder result.json
python3 $S/fx_show.py --field E1 E2       # candidate evidence per field
mkdir -p $FX_WORK/answers && cp answers_example.json $FX_WORK/answers/b1.json
cp claims_example.json $FX_WORK/claims.json   # paper-level key claims (step 3)
python3 $S/fx_finalize.py                 # verify + write result.json / field_table.csv / .md
```

EXAMPLE output of the last command (illustrative):

```
status=answered answered=5/5 counts={'reported': 3, 'not_reported': 1, 'source_conflict': 1, 'extraction_failed': 0} errors=0 warnings=0
```

What the example shows:
- E2: the abstract (91%) and Table 1 (89±2†) disagree, so the field is `source_conflict` with both values, the
  table cell bound to row `B` and column `80 °C`, and the footnote marker `†` decoded into `statistic`.
- E4: no turnover frequency anywhere: `not_reported` with the searched terms (absent is not zero).
- E5: hedged wording ("might degrade") is kept as `speculation`, not upgraded to a fact.
- Change any quote by one word and rerun `fx_finalize.py`: the record fails the verbatim check.
