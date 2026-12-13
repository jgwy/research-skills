---
name: multi-step-data-analysis
description: "Required for every 多步骤数据分析 Agent case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Multi-step pipeline (import, field mapping, cleaning, statistics, figure, report) with a step ledger of row counts, CSV/SQLite reconciliation and a report whose numbers are machine-checked against the analysis outputs."
---

## Reconciliation across measurement units

To compare numeric physical quantities, declare a JSON file of units and pass `reconcile --units RULES.json --map "left_field=right_field" --write-common`. Key each quantity rule by its first-source mapped field, with `unit_to`, `unit_map` (positive factors to the target), and optional `a_unit_column`, `b_unit_column`, `a_unit`, `b_unit`. Inline source units are supported. Keep identifier columns under `--text-cols`. Inspect the unmatched records and per-side unresolved counts. Use the `*_confirmed.csv` projection for downstream work: its measurement values are in declared units, and the sibling matched-rows ledger locates both source occurrences. The legacy `*_common.csv` preserves the first source’s full records, including fields outside the comparison.


# 多步骤数据分析 Agent (Multi-step data analysis agent) - dakit skill

Start here: run step 1 now. This skill turns one case (`/input/case.json` + materials under `/input`) into verifiable
deliverables under `/app/output` and a contract-complete `/app/output/result.json`. All numbers come from the bundled
kit (`scripts/da.py`, stdlib-only, uses numpy/scipy/matplotlib when present), completed kit steps are logged, and the run
ends with a check that lists the numbers you wrote that match no computed value.

### Reconcile identifiers before routing data downstream

Read the declared field types. For a CSV and SQLite mirror, start with `da.py reconcile TABLE.csv DATA.sqlite::TABLE --map id=id,value=value --text-cols id --exact-numeric --name mirror` (replace names). The first-table identifier labels in `--text-cols` preserve leading zeros, spelling and case. Exact decimal comparison treats different serializations of an equal number as equal; select rounded comparison only if the source contract supplies a tolerance or precision rule. The side, original data-row ordinal, and mapped values for every excess occurrence are in `evidence/mirror_unmatched.csv`. Match on every field whose agreement matters. A projection cannot prove agreement on omitted fields.

If the work order requires a cross-confirmed subset, add `--write-common`. This writes `evidence/mirror_common.csv` with original first-source fields and matched multiplicities for downstream profile, analysis and plotting. For the downstream profile carry identical identifier declarations through with `profile TABLE --text-cols id`. Keep the unmatched records as a separate deliverable. Report the overlap denominator and describe how the subset affects interpretation. If a source has explicit precedence, analyze that source, not the intersection.

## Ground rules (budget: 64 model requests, 900 s, 16k tokens per reply; bash calls are time-limited)
- Work alone: no subagents, no web search, no external APIs. Use only `/input` materials (and the case's own
  endpoint if it explicitly gives one). Facts not in the materials are "not provided", never invented.
- Aim for about 25-40 tool calls. Batch shell commands with `&&`. Never print a whole data file (long output is cut);
  the kit prints compact summaries and writes full results to files.
- Never modify `/input`. Never impute, delete or "fix" values without a stated rule; keep raw values next to cleaned
  ones. Missing, not-detected/below-limit, sentinel codes, invalid and true zero are different things.
- Time: every kit command ends with `[dakit] N s since start`. Past ~420 s skip optional extras; past ~600 s go
  straight to step R/F. Run a first `finalize` as soon as the main results and a short report exist, then improve.
- Write replies in short steps (no single giant reply). If time or requests run short, finalize what you have
  (step F) - a partial result that states its limits beats none.
- Language: write report.md and all prose in the language of `task_instruction` (English instruction -> English, even
  when the contract descriptions are Chinese; Chinese instruction -> Chinese); field names stay as in the contract.
- Open-ended instruction (no concrete question given): choose one question the data can answer fairly, say why, and
  prefer a design that compares like with like (see "Design check" below).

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

## Step 3 - plan the pipeline (no tool call; keep it in report.md)
Steps: import -> field mapping -> quality checks -> cleaning decisions -> statistics -> figure -> report. Each step
names its input file, rule, output file and row count. Record the step ledger as you go in `/app/work/ledger.json`
(list of {step, input, rule, rows_in, rows_out, output}) and copy it to `/app/output/evidence/step_ledger.json`.

## Step 4 - import and field mapping (2-3 calls)
- `python3 $S/da.py profile` each file, `schema` each database.
- Map fields across sources by the dictionary (names may be abbreviated or reordered): write the mapping table
  (source A field, source B field, unit, type, meaning) and prove it with
  `python3 $S/da.py reconcile /input/<a> "/input/<db>::SELECT <cols in A order> FROM <t>" --by-position --name a_vs_db`.
  Identical multisets -> the sources agree; otherwise list the differing rows and decide which source is primary.

## Step 5 - quality and cleaning decisions (1-2 calls)
From the profiles: missing (by kind), outliers (Tukey / MAD; check against physical bounds from the dictionary),
exact and near duplicates (same key fields). Decide per issue: keep / flag / exclude, with the reason, and the effect on
row counts. If a cleaning rule set is needed, use `clean --rules` (see `python3 $S/da.py clean -h`; rule keys:
type, missing_tokens, sentinels, unit_map, valid_min/max, out_of_range, dedup key). Run the main statistic with and
without the contested rows (`--dedup exact`, `--where`) when the choice could matter.

## Step 6 - statistics and figure (2-4 calls)
`compare` (groups), `corr`, `regress` or `crosstab` as the question requires; then one `plot` matched to the
question (box + points for group comparisons; scatter for relations). Use `--where` to define subsets (e.g. a
specific level) and say so.

## Step 7 - report with number backfill
Write report.md (structure below) by copying numbers from `stats/*.md` and `figures/*_summary.csv`; every number must
be traceable (finalize lists the unmatched ones). Include the step ledger table and the field-mapping table.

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
