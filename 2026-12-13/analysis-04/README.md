# multi-step-data-analysis (dakit 1.1.0)

Skill for **多步骤数据分析 Agent / Multi-step data analysis agent** cases: `/input/case.json` (case_id, task instruction, output_contract) plus data
files, dictionaries and SQLite databases under `/input`. It produces verifiable deliverables under `/app/output` and a
contract-complete `result.json`.

## What it adds over a plain agent
- A stdlib-only kit (`scripts/da.py`, `scripts/dalib.py`) that does the error-prone parts deterministically: typed
  parsing of missing / sentinel / censored / text-in-numeric values, profiling, read-only SQLite discovery and saved
  queries, CSV-vs-database reconciliation, statistics with assumption checks, effect sizes and CIs, publication
  figures with per-point data traces, rule-driven cleaning with a recounted quality report, logged executions.
- Provenance: completed kit steps are logged (`logs/run_log.jsonl`, inputs with sha256), `rerun.sh`
  replays the analysis, `evidence/artifact_manifest.json` hashes every output.
- A number-consistency check: `finalize` lists numbers in `report.md` / `answer.json` that match no value in the kit
  outputs, the input texts or a short list of conventions. It skips integers up to 12, years, dates, headings and
  figure/table labels, and a match can be coincidental: it helps catch drift, it does not prove a number right.
- Statistics use scipy when it is installed. Without it (or with `DA_PURE=1`) pure-Python paths are used; in a random
  comparison (n = 3-40 per group, with and without ties; t, F and chi-square tails down to 1e-280) they agreed with
  scipy 1.18 / statsmodels to 1e-11 relative error: Welch, Student, ANOVA, Welch ANOVA, Kruskal-Wallis, Brown-Forsythe,
  Mann-Whitney, Wilcoxon, Pearson, Spearman, chi-square test, OLS, Holm/BH, D'Agostino K2. Exceptions: K2 on exactly
  symmetric samples, p of a perfect rank correlation. Not compared: Dunn. Shapiro-Wilk, Tukey, Games-Howell need scipy.

## Use
```bash
S=/skills/weekly-skill/scripts
python3 $S/da.py start                        # inventory + skeleton result.json
python3 $S/da.py profile /input/data.csv      # column profile
python3 $S/da.py compare --data /input/data.csv --value y --group g --name q1 --sensitivity
python3 $S/da.py plot --kind box --data /input/data.csv --y y --group g --unit "mg/L" --name fig1
python3 $S/da.py finalize                     # result.json + manifest + rerun.sh + number check
```
`DA_OUT`, `DA_WORK`, `DA_INPUT` override `/app/output`, `/app/work`, `/input`; `DA_PURE=1` forces the pure-Python
paths. Requirements: Python >= 3.8. Optional: numpy, scipy (exact Shapiro-Wilk, Tukey / Games-Howell), matplotlib
(PDF/PNG; without it figures are SVG only).

## Minimal example (EXAMPLE ONLY - invented data, not a test case)
`examples/example_case.json` shows the input shape; `examples/example_answer.json` shows the shape of an
`answer.json` that `finalize` turns into `result.json`. Values there are placeholders.

## Limits
- Not for: experimental design, sample-size planning, causal inference, mixed / multilevel models, survival
  analysis, database writes or administration, paper writing.
- Normality tests are guides, not gates; small samples (n < 8 without scipy) are not tested.
- The kit flags outliers; it never removes them unless a rule says so. It never imputes.
- Figures are not inspected visually; QA is numeric (sizes, dpi, fonts, rows plotted).

## Maintenance
Version 1.1.0. Single-file CLI; add a subcommand in `da.py` and a helper in `dalib.py`. Self-test: run the example
commands above with `DA_INPUT` pointing at a folder holding `examples/example_case.json` renamed to `case.json`
plus a CSV.

## Changes in kit 1.1.0
- `compare` adds a design check for observational data: standardised mean difference of every other numeric column
  between the groups (inputs/conditions that differ between groups confound the comparison) and a count of units that
  occur in several groups (a within-unit `paired` comparison is then possible). Written to `stats/<name>.json`
  (`design_check`) and the `.md` report.
- `finalize` puts an optional reviewer-facing `summary` (from answer.json) right after `case_id` in result.json.
- Provisional result: until the first `finalize`, every kit step rewrites `result.json` with the fields already answered
  in answer.json and, for the rest, a `PROVISIONAL` object built from the files written so far (`run_status.status` =
  `provisional`). It never edits answer.json, a finalized result.json or one changed by hand.


### Reconcile identifiers before routing data downstream

Read the declared field types. For a CSV and SQLite mirror, start with `da.py reconcile TABLE.csv DATA.sqlite::TABLE --map id=id,value=value --text-cols id --exact-numeric --name mirror` (replace names). The first-table identifier labels in `--text-cols` preserve leading zeros, spelling and case. Exact decimal comparison treats different serializations of an equal number as equal; select rounded comparison only if the source contract supplies a tolerance or precision rule. The side, original data-row ordinal, and mapped values for every excess occurrence are in `evidence/mirror_unmatched.csv`. Match on every field whose agreement matters. A projection cannot prove agreement on omitted fields.

If the work order requires a cross-confirmed subset, add `--write-common`. This writes `evidence/mirror_common.csv` with original first-source fields and matched multiplicities for downstream profile, analysis and plotting. Keep the unmatched records as a separate deliverable. Report the overlap denominator and describe how the subset affects interpretation. If a source has explicit precedence, analyze that source, not the intersection.

## Reconciliation across measurement units

To compare numeric physical quantities, declare a JSON file of units and pass `reconcile --units RULES.json --map "left_field=right_field" --write-common`. Key each quantity rule by its first-source mapped field, with `unit_to`, `unit_map` (positive factors to the target), and optional `a_unit_column`, `b_unit_column`, `a_unit`, `b_unit`. Inline source units are supported. Keep identifier columns under `--text-cols`. Inspect the unmatched records and per-side unresolved counts. Use the `*_confirmed.csv` projection for downstream work: its measurement values are in declared units, and the sibling matched-rows ledger locates both source occurrences. The legacy `*_common.csv` preserves the first source’s full records, including fields outside the comparison.
