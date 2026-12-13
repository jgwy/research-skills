# stats-analysis-interpretation (dakit 1.2.0)

Skill for **统计分析与结果解读 / Statistical analysis and result interpretation** cases: `/input/case.json` (case_id, task instruction, output_contract) plus data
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
Version 1.2.0. Single-file CLI; add a subcommand in `da.py` and a helper in `dalib.py`. Self-test: run the example
commands above with `DA_INPUT` pointing at a folder holding `examples/example_case.json` renamed to `case.json`
plus a CSV.

## Changes in kit 1.2.0
- Post hoc p values no longer underflow. Dunn uses the complementary error function for the two-sided normal tail
  (kit 1.1.0 computed 1 - cdf, which printed "<1e-300 (underflow)" for p near 1e-21). Tukey HSD and Games-Howell:
  scipy integrates the studentized-range tail numerically and returns 0 (or an inaccurate value) below about 1e-9;
  there the kit reports the Bonferroni bound (pairs x two-sided t tail at q / sqrt(2)), printed as "<x" and flagged
  `posthoc_p_is_upper_bound` in `stats/<name>.json`. At the 1e-9 switch point the bound exceeds scipy's value by
  0.04-3% for df >= 30 (k = 3-6) and by up to 35% for df = 10; it is never smaller than the exact tail.
- With a Dunn post hoc (skewed groups), `compare` also reports Games-Howell simultaneous 95% CIs and p for each mean
  difference (`games_howell_p` in `stats/<name>.json`), so pairwise differences always have an adjusted interval.

## Changes in kit 1.1.0
- `compare` adds a design check for observational data: standardised mean difference of every other numeric column
  between the groups (inputs/conditions that differ between groups confound the comparison) and a count of units that
  occur in several groups (a within-unit `paired` comparison is then possible). Written to `stats/<name>.json`
  (`design_check`) and the `.md` report.
- `finalize` puts an optional reviewer-facing `summary` (from answer.json) right after `case_id` in result.json.
- Provisional result: until the first `finalize`, every kit step rewrites `result.json` with the fields already answered
  in answer.json and, for the rest, a `PROVISIONAL` object built from the files written so far (`run_status.status` =
  `provisional`). It never edits answer.json, a finalized result.json or one changed by hand.


### Pairing at the independent-unit level

When two conditions measure the same units, use `da.py paired --data TABLE --id UNIT --cond PHASE --a BEFORE --b AFTER --value MEASUREMENT --name CHANGE`. The difference is AFTER minus BEFORE. Agree from the dictionary whether repeated rows measure the same unit and condition before averaging. Missing identifiers never form a pair. The unit ledger records counts of valid measurements for each named unit, including units with unusable observations in both conditions; unmatched rows and invalid measurements are counted separately. Cite `stats/CHANGE_units.csv` and `stats/CHANGE_pairs.csv` with the estimated difference and its confidence interval. With very few pairs describe the observed changes and sensitivity, and explicitly address the assumed distribution of independent unit differences. If standard errors cannot be estimated, report the observed differences without a t significance claim.

## Independent measurement units

When several readings belong to the same independent unit, define that unit with `compare --unit-id FIELD` and repeat the option for a composite key. Every included unit contributes one within-unit mean; the unit ledger traces it back to every original data row. A unit assigned to multiple groups requires a paired or repeated-measures treatment. This equal-unit estimand is appropriate only when the research question concerns the average independent unit; a station-weighted marginal mean answers a different question.
