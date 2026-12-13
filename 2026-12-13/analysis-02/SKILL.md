---
name: stats-analysis-interpretation
description: "Required for every 统计分析与结果解读 case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Descriptive and inferential statistics with assumption checks, automatic test choice, effect sizes with confidence intervals, multiple-comparison control, CSV/SQLite reconciliation and a number-consistency check of the written interpretation."
---

## Independent measurement units

When several readings belong to the same independent unit, define that unit with `compare --unit-id FIELD` and repeat the option for a composite key. Every included unit contributes one within-unit mean; the unit ledger traces it back to every original data row. A unit assigned to multiple groups requires a paired or repeated-measures treatment. This equal-unit estimand is appropriate only when the research question concerns the average independent unit; a station-weighted marginal mean answers a different question.


# 统计分析与结果解读 (Statistical analysis and result interpretation) - dakit skill

Start here: run step 1 now. This skill turns one case (`/input/case.json` + materials under `/input`) into verifiable
deliverables under `/app/output` and a contract-complete `/app/output/result.json`. All numbers come from the bundled
kit (`scripts/da.py`, stdlib-only, uses numpy/scipy/matplotlib when present), completed kit steps are logged, and the run
ends with a check that lists the numbers you wrote that match no computed value.

## Ground rules (budget: 64 model requests, 900 s, 16k tokens per reply; bash calls are time-limited)
- Work alone: no subagents, no web search, no external APIs. Use only `/input` materials (and the case's own
  endpoint if it explicitly gives one). Facts not in the materials are "not provided", never invented.
- Aim for about 25-40 tool calls. Batch shell commands with `&&`. Never print a whole data file (long output is cut);
  the kit prints compact summaries and writes full results to files.
- Never modify `/input`. Never impute, delete or "fix" values without a stated rule; keep raw values next to cleaned
  ones. Missing, not-detected/below-limit, sentinel codes, invalid and true zero are different things.
- Time: every kit command ends with `[dakit] N s since start`. Past ~420 s skip optional extras; past ~600 s go
  straight to step R/F. Run a first `finalize` as soon as the main results and a short report exist, then improve.
- Figures cannot be viewed here (`read_image` is refused): never open a PNG; the kit's `figures/*_qa.json` and
  `*_caption.md` are the figure check. Run any helper script through `python3 $S/da.py run --name N -- python3 F.py`
  so it is logged and replayed by `rerun.sh`.
- Write replies in short steps (no single giant reply). If time or requests run short, finalize what you have
  (step F) - a partial result that states its limits beats none.
- Language: write report.md and all prose in the language of `task_instruction` (English instruction -> English, even
  when the contract descriptions are Chinese; Chinese instruction -> Chinese); field names stay as in the contract.
- Open-ended instruction (no concrete question given): choose one question the data can answer fairly, say why, and
  prefer a design that compares like with like (see "Design check" below). If the same units (a recipe, specimen,
  subject: rows identical in every design column) are measured under several conditions (ages, times, doses), a
  within-unit contrast (`paired`, unit key built in SQL from those columns) is usually the fair question; prefer it
  to a between-group contrast whose groups differ in composition, and say how many units contribute.

## Paths
`S=/skills/weekly-skill/scripts` (if that path does not exist, use the `scripts/` folder next to this SKILL.md).
Outputs: `/app/output/{tables,stats,figures,queries,profile,code,logs,evidence}`, `report.md`, `rerun.sh`, `result.json`.
DATA arguments: a file (`/input/x.csv`, `.tsv`, `.xlsx#Sheet`, `.json`) or SQLite `db.sqlite::SELECT ...` / `db.sqlite::table`.

## Step 1 - inventory (1 call)
```bash
S=/skills/weekly-skill/scripts; [ -d $S ] || S=$(dirname $(find / -maxdepth 6 -name da.py -path '*scripts*' 2>/dev/null | head -1)); python3 $S/da.py start
```
It lists files, tables and databases, records sha256 and versions, writes `/app/work/answer.json` (one key per
`output_contract` field) and a `result.json` that later kit steps refresh, marked PROVISIONAL, until `finalize` replaces it.

## Step 2 - read the materials (1-3 calls)
`cat` the data dictionary, rules, work order, schema notes and any instruction text in full (`head -c 6000` for long
ones). Note per field: meaning, type, unit, allowed range, missing codes, keys, and what the case asks for exactly.
Read the case instruction literally: every requested item becomes a row in your coverage table (step R).

## Step 3 - profile and reconcile (2-3 calls)
- `python3 $S/da.py profile /input/<data>` for each table; `python3 $S/da.py schema /input/<db>` for each database.
- If both a file and a database hold the data: `python3 $S/da.py reconcile /input/<file> "/input/<db>::SELECT <cols in file order> FROM <table>" --by-position --name file_vs_db`.
- Decide the analysis unit and the grouping variable from the dictionary (coded classes are categories, not numbers).
- Duplicates: exact duplicate rows in measurement data may be genuine repeats or entry errors; never drop silently.
  Use `--sensitivity` on `compare` to show whether removing them changes the conclusion.
- Outliers: screen only the variables you analyse (flags on other columns are not relevant to the question). Keep
  them unless the dictionary gives a physical bound they violate. `compare --sensitivity` already reruns without
  per-group Tukey outliers of the analysed variable and states the direction of the change: copy that, do not guess it.
- Do not run `clean` on data that need no cleaning (it adds noise); record "no cleaning needed" with the profile as evidence.

## Step 4 - statistics (2-6 calls; one call per question)
- Group differences: `python3 $S/da.py compare --data D --value Y --group G --name <q> --sensitivity`.
  The kit reports descriptives with CI, normality per group, Brown-Forsythe, the primary test and why, parametric and
  rank-based alternatives, effect size with CI, post hoc with Holm (or Tukey / Games-Howell) for k > 2.
- Associations: `corr` (Spearman primary for skewed variables; Holm across pairs); dose-response or prediction:
  `regress` (report slope with CI, R2, residual checks); categorical: `crosstab`.
- Several outcomes tested on the same groups = a family: state the family and apply Holm across the primary p values
  (compute with python if needed and save to `stats/family_holm.json` so finalize can check it).
- One figure that matches the question (`plot --kind box` for group comparisons with points; `scatter --fit` for
  relations). Bar-of-means only with raw points and a stated error-bar definition.

- Paired designs (same units measured under two conditions): When two conditions measure the same units, use `da.py paired --data TABLE --id UNIT --cond PHASE --a BEFORE --b AFTER --value MEASUREMENT --name CHANGE`. The difference is AFTER minus BEFORE. Agree from the dictionary whether repeated rows measure the same unit and condition before averaging. Missing identifiers never form a pair. The unit ledger records counts of valid measurements for each named unit, including units with unusable observations in both conditions; unmatched rows and invalid measurements are counted separately. Cite `stats/CHANGE_units.csv` and `stats/CHANGE_pairs.csv` with the estimated difference and its confidence interval. With very few pairs describe the observed changes and sensitivity, and explicitly address the assumed distribution of independent unit differences. If standard errors cannot be estimated, report the observed differences without a t significance claim.
- Multiplicative change: When the work order asks for proportional change on a positive ratio-scale measurement, pass `--ratio` to the paired command. It takes one log ratio per independent unit after within-cell averaging, then back-transforms their mean and confidence interval. Interpret the interval only if independent-unit log differences are compatible with the chosen t model. A nonpositive value makes the requested full-pair ratio unavailable. The absolute change stays available.

- Pairwise verdicts come from the kit: when mean-based and rank-based tests disagree the pair is INCONCLUSIVE -
  say so; "not significant" never means "no difference". Use the multiplicity-adjusted post hoc CI when reporting
  pairwise differences (with a Dunn post hoc the kit adds Games-Howell simultaneous CIs and p); label unadjusted CIs
  as such. Tukey / Games-Howell / Dunn-Holm p are already family-wise: never Holm-adjust them again, and copy tiny p
  values from the kit (a "<x" value is an upper bound) instead of recomputing them in your own script.

## Step 5 - interpretation (in report.md)
For each question: estimate + CI + effect size + magnitude label + test + p (exact, not "p<0.05" only), then a plain
statement of what it means and does not mean: statistical vs practical significance (compare the difference with the
measurement resolution / units), CI is about the mean difference not individual values, no causal language for
observational data, multiple-comparison status, robustness (parametric vs rank-based agreement, dedup sensitivity),
assumption violations and their consequence, data-version caveats. Avoid "proves"; prefer "is compatible with".

## Step R - write report.md (1-2 calls)
Write `/app/output/report.md` with these sections (concise, numbers copied from kit outputs, each with its file):
1. **Task and inputs** - case_id, files with sha256 (from `evidence/input_manifest.json`), data version/variant notes.
2. **Results** - the answer to every requested item, with units, n, CI/effect size where relevant, and the output file
   that holds each number (`stats/x.md`, `queries/q.csv`, `tables/...`, `figures/...`).
3. **Methods and rules** - what was done and why (test choice, cleaning rules, query logic), alpha, CI level, seeds.
4. **Seven checkpoints** - a table with one row each for: missing values, outliers, duplicate records, statistical
   assumptions, chart choice, code execution, database fields -> what was checked, what was found (counts), action,
   evidence file. Write "not applicable: reason" rather than leaving a row out.
5. **Quality and reproducibility** - row flow (loaded -> filtered -> analysed), CSV/DB reconciliation, self-checks,
   environment versions, `rerun.sh`.
6. **Exceptions and uncertainty** - missing materials, failed queries/commands (kept in logs), unresolved anomalies,
   items needing human confirmation, limits of interpretation. Separate "material missing", "cannot determine" and
   "run failure".
7. **Coverage** - each requested item -> done / partial / not possible (why).

## Design check (observational data; any group comparison)
`compare` appends a **Design check** when the groups differ in other columns (standardised mean difference >= 0.5)
or when the same unit (identical values in every other column) occurs in several groups. Treat it as a result, not
a footnote: (a) for imbalanced columns that are inputs/conditions set before the outcome (dose, batch, site,
instrument, baseline value), name them in the interpretation and limits (the group difference is not attributable to the grouping
factor alone); columns that are other measured outcomes of the same units are not confounders; (b) if units repeat across groups, add the within-unit comparison (`paired`, unit key
built in SQL) and report both; (c) if neither is possible, adjust with `regress` (group dummy + the imbalanced columns)
or stratify, and say which estimate answers the question.

## Step F - finalize (1-2 calls)
Fill `/app/work/answer.json`: one key per `output_contract` field (keep the exact key names; keep `case_id`), plus
`"summary"`: 3-6 sentences with the direct answer to each requested item (key numbers, units, n), the main caveat and
the overall status - a reviewer reads it first. Each
value is a compact object or string: the substantive answer (key numbers with units), the evidence files, and
status/uncertainty for that field. Keep it under ~25 KB; long tables stay in files and are referenced by path.
```bash
python3 $S/da.py finalize        # writes result.json, evidence/artifact_manifest.json, rerun.sh, number check
```
If it reports unmatched numbers, fix the typo or compute the value with the kit (so it lands in stats/ or queries/),
then run finalize again. Valid JSON matters: write answer.json with a Python heredoc (`json.dump`) rather than by hand
if it contains quotes. Finish with a 3-line summary in chat (status, main result, main limitation).

## Kit reference (`python3 $S/da.py <cmd> -h`)
| command | does | main outputs |
|---|---|---|
| `start` | inventory, profiles, skeleton result.json | `/app/work/probe.json`, `evidence/input_manifest.json` |
| `profile DATA [--where c=v]` | per-column kinds (num/missing/sentinel/censored/text), missing tokens, Tukey/MAD outliers, exact + normalised duplicates, units in cells, decimals | `profile/*.md/json` |
| `schema DB` | tables, row counts, declared types vs storage classes, PK/FK, distinct counts, examples | `queries/schema_*.md` |
| `sql DB "SELECT ..." --name q --purpose "..." [--expect-rows N]` | read-only query, saved .sql/.csv/.json with row count, NULL counts; failures kept as `.error.json` | `queries/q.*` |
| `reconcile A B [--by-position | --map a=b,..]` | do two sources hold the same rows (multiset), per-column sums | `evidence/*.json` |
| `compare --data D --value Y --group G [--dedup exact] [--sensitivity] [--where 'col=a|b'] [--where 'x>0']` | descriptives + CI, Shapiro/K2 normality, Brown-Forsythe, automatic test choice (Welch t / Mann-Whitney; ANOVA / Welch ANOVA / Kruskal), effect sizes with CI (Hedges g, eta2/omega2 bootstrap CI, rank-biserial, epsilon2), post hoc (Tukey / Games-Howell / Holm), row flow | `stats/*.md/json` |
| `paired --data D --id ID --cond C --a level1 --b level2 --value Y` | paired design (long format; repeats averaged): mean difference + CI, paired t, Wilcoxon, dz with CI | `stats/` |
| `corr --data D --cols a,b,c [--method spearman]` | Pearson + Spearman with CIs, Holm | `stats/` |
| `regress --data D --y Y --x a,b [--log-y]` | OLS, coefficient CIs, R2, residual normality / heteroscedasticity | `stats/` |
| `crosstab --data D --row a --col b` | chi-square, Cramer V, expected-count warning, Fisher 2x2 | `stats/` |
| `clean --rules rules.json` | rule-driven cleaning: snapshot, cleaned table, cell change log, issues, quality report recounted from the written table | `tables/` |
| `plot --kind box|violin|strip|bar|hist|scatter|line --data D --y Y [--group G] [--x X] [--fit pooled|group|both]` | figure (SVG+PDF+600 dpi PNG, 89 mm fixed width, Okabe-Ito + marker shapes), per-point data trace, summary, QA, caption generated from the drawn elements | `figures/` |
| `figure --spec spec.json` | multi-panel figure (panels take the plot options; letters a, b, ...; shared legend) | `figures/` |
| `run --name N -- cmd ...` | logged execution: command, exit code, time, stdout/stderr, script copy + hash | `logs/`, `code/` |
| `check FILE...` | numbers in a text that match no value in the kit outputs or input texts (small integers, years, labels skipped) | `evidence/number_check.json` |
| `finalize` | result.json from answer.json + manifest + rerun.sh + number check | `result.json` |

Statistics conventions used by the kit: alpha 0.05, 95% CIs (t-based for means, Fisher z for correlations, Hedges &
Olkin normal approximation for g, percentile bootstrap with seed 20261119 for eta2 and median differences), Holm for
families of pairwise tests, Brown-Forsythe (median-centred Levene) for variances, Shapiro-Wilk (scipy) or
D'Agostino-Pearson K2 (pure Python) for normality. With n >= 30 per group a rejected normality test alone does not
switch the mean comparison to a rank test (CLT); both results are reported and their agreement is stated.
