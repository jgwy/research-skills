# research-data-cleaning (dakit 1.0.0)

Skill for **科研数据清洗与处理 / Research data cleaning and processing** cases: `/input/case.json` (case_id, task instruction, output_contract) plus data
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

## Cleaning outputs (`da.py clean --rules rules.json`)
- `tables/<name>.csv`: cleaned table; numeric columns hold numbers only, with `<field>_state` (value, not_detected,
  censored_lt, missing_sentinel, blank, invalid_set_missing, unparsed_text, not_applicable, ...) and `<field>_limit`
  companion columns; a split composite column is kept as `<column>_source_text`; a changed unit column keeps
  `<unit>_source`.
- `_raw_input.<ext>` (byte-identical copy, sha256 checked) and `_raw_snapshot.csv` (cell-level, with source row);
  `_rules.json`; `_changes.csv` (one row per changed cell or removed row: raw, new, rule); `_issues.csv`;
  `_manual_review.csv` (one row per source row needing a human); `_quality_report.json/.md` (per-field counts, cell
  states, duplicate groups, row checks; `self_checks` recount the report from the written CSV).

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
Version 1.0.0. Single-file CLI; add a subcommand in `da.py` and a helper in `dalib.py`. Self-test: run the example
commands above with `DA_INPUT` pointing at a folder holding `examples/example_case.json` renamed to `case.json`
plus a CSV.


### Composite identities and scoped quality rules

Read the identity and category definitions before deduplication. Set `dedup.key` to all fields defining one physical record; specify `normalize: false` where the identity is case-sensitive. The cleaner retains and flags rows missing any identity component. Only equal cleaned records and equal missingness states qualify for automatic removal under `remove_identical`. Differences in case-sensitive category labels remain visible in the conflict report. If spelling variants are documented as equivalent, normalize them in that field's rule first. Row checks can restrict applicability with a `when` object naming original columns and their exact cleaned values. Consult the changes, issues, manual-review and row-count files together; a consistent total cannot resolve an ambiguous identity.
