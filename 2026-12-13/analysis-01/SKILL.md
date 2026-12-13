---
name: research-data-cleaning
description: "Required for every 科研数据清洗与处理 case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Rule-driven cleaning of research tables (missing/sentinel/censored values, outliers, duplicates, units, encodings, dates) with a raw snapshot, cell-level change log, field-level quality report that is recounted from the cleaned table, and a rerun script."
---

# 科研数据清洗与处理 (Research data cleaning and processing) - dakit skill

Start here: run step 1 now. This skill turns one case (`/input/case.json` + materials under `/input`) into verifiable
deliverables under `/app/output` and a contract-complete `/app/output/result.json`. All numbers come from the bundled
kit (`scripts/da.py`, stdlib-only, uses numpy/scipy/matplotlib when present), completed kit steps are logged, and the run
ends with a check that lists the numbers you wrote that match no computed value.

### Composite identities and scoped quality rules

Read the identity and category definitions before deduplication. Set `dedup.key` to all fields defining one physical record; specify `normalize: false` where the identity is case-sensitive. The cleaner retains and flags rows missing any identity component. Only equal cleaned records and equal missingness states qualify for automatic removal under `remove_identical`. Differences in case-sensitive category labels remain visible in the conflict report. If spelling variants are documented as equivalent, normalize them in that field's rule first. Row checks can restrict applicability with a `when` object naming original columns and their exact cleaned values. Consult the changes, issues, manual-review and row-count files together; a consistent total cannot resolve an ambiguous identity.

## Ground rules (budget: 64 model requests, 900 s, 16k tokens per reply; bash calls are time-limited)
- Work alone: no subagents, no web search, no external APIs. Use only `/input` materials (and the case's own
  endpoint if it explicitly gives one). Facts not in the materials are "not provided", never invented.
- Aim for about 25-40 tool calls. Batch shell commands with `&&`. Never print a whole data file (long output is cut);
  the kit prints compact summaries and writes full results to files.
- Never modify `/input`. Never impute, delete or "fix" values without a stated rule; keep raw values next to cleaned
  ones. Missing, not-detected/below-limit, sentinel codes, invalid and true zero are different things.
- Time: every kit command ends with `[dakit] N s since start`. Past ~420 s skip optional extras; past ~600 s go
  straight to step R/F. Run a first `finalize` as soon as the main results and a short report exist, then improve.
- Do not read the kit source (`sed`/`grep` on da.py): this page and `da.py <cmd> -h` document every option.
- Think briefly per step: when a value is ambiguous, let the kit flag it for
  manual review and move on instead of reasoning it out at length; record the doubt in the exceptions.
- Safety net: after `clean` the kit fills still-PENDING contract fields of `answer.json`/`result.json` with
  PROVISIONAL pointers to the outputs, so a run cut off by the time limit still delivers content. Replace them with
  your own answer and run `finalize` (it lists any field still provisional).
- Write replies in short steps (no single giant reply). If time or requests run short, finalize what you have
  (step F) - a partial result that states its limits beats none.
- Language: answer in the language of the case instruction (Chinese instruction -> Chinese prose; field names stay as in the contract).

## Paths
`S=/skills/weekly-skill/scripts` (if that path does not exist, use the `scripts/` folder next to this SKILL.md).
Outputs: `/app/output/{tables,stats,figures,queries,profile,code,logs,evidence}`, `report.md`, `rerun.sh`, `result.json`.
DATA arguments: a file (`/input/x.csv`, `.tsv`, `.xlsx#Sheet`, `.json`) or SQLite `db.sqlite::SELECT ...` / `db.sqlite::table`.

## Step 1 - inventory (1 call)
```bash
S=/skills/weekly-skill/scripts; [ -d $S ] || S=$(dirname $(find / -maxdepth 6 -name da.py -path '*scripts*' 2>/dev/null | head -1)); python3 $S/da.py start
```
It lists every file, profiles tables and SQLite databases, records sha256 and package versions, and writes a
contract-complete `result.json` skeleton plus `/app/work/answer.json` (one key per `output_contract` field).

For instrument streams and multi-file releases, keep using this workflow. Use its custom calculation step for study-specific identities, amendments, alignment and missing intervals. Write the requested tables as soon as the first reconciliation is available. Match each requested JSON field type literally, especially a count versus a list or an object.

## Step 2 - read the materials (1-3 calls)
`cat` the data dictionary, rules, work order, schema notes and any instruction text in full (`head -c 6000` for long
ones). Note per field: meaning, type, unit, allowed range, missing codes, keys, and what the case asks for exactly.
Read the case instruction literally: every requested item becomes a row in your coverage table (step R).

## Step 3 - profile every table (1-2 calls)
`python3 $S/da.py profile /input/<table>` for each data file. Read: missing tokens and sentinel codes per column,
text in numeric columns, units written in cells, mojibake counts, spelling variants, duplicate rows, outliers.
For aggregate tables (each row is a published summary statistic, not a raw measurement) check whether units are
given per row, and judge plausibility only with the rules the dictionary, QC rules and work order state (ranges,
internal consistency between the summary columns the table actually has); never recompute population statistics.

If an observation is printed as an inequality and its unit can appear inline or in another column, see the [optional source-bound ledger](references/source-bounds.md). It adds a qualified measurement table to this workflow.

## Step 4 - write the rules file (1 call) and clean (1 call)
Write `/app/work/rules.json` from the dictionary, QC rules and work order (each rule must cite its source: put the
citation in a `"why"` string inside each column rule; the kit copies the rules file next to the cleaned table). Template (an
example, not a case answer; adapt every name):
```json
{"name": "cleaned", "input": "/input/table.csv", "sentinels": [-999],
 "missing_tokens": ["pending"],
 "token_meaning": {"pending": "not_reported", "n.q.": "not_quantified", "-999": "missing_sentinel"},
 "columns": {
  "station_id": {"type": "id", "why": "dictionary: key, whitespace not meaningful"},
  "season":     {"type": "category", "map": {"dry": "dry season"}, "why": "dictionary: allowed labels"},
  "unit":       {"type": "keep"},
  "n_obs":      {"type": "number", "valid_min": 1, "decimals": 0},
  "median":     {"type": "number", "unit_column": "unit", "unit_map": {"kPa": 1, "hPa": 0.1}, "unit_to": "kPa", "valid_min": 0},
  "p90":        {"type": "number", "unit_column": "unit", "unit_map": {"kPa": 1, "hPa": 0.1}, "unit_to": "kPa", "valid_min": 0},
  "recovery_pct": {"type": "number", "valid_min": 50, "valid_max": 150, "out_of_range": "set_missing"},
  "date":       {"type": "date", "date_formats": ["%Y-%m-%d", "%d.%m.%Y"]}},
 "row_rules": [{"when": {"parameter": "X"}, "columns": {"median": {"valid_max": 50}}}],
 "row_checks": [{"expr": "median <= p90", "why": "dictionary: percentile order"}],
 "dedup": {"key": ["station_id", "season", "parameter"], "keep": "first", "action": "remove_identical"},
 "outliers": {"method": "iqr", "k": 3, "level": "extreme", "group_by": "parameter"}}
```
Column rule keys: `type` (number|text|category|id|date|keep), `rename`, `missing_tokens`, `sentinels`,
`token_meaning` (also top level: what each code MEANS per the dictionary, e.g. not_detected / not_reported /
not_applicable / missing_sentinel; written to the state column), `decimal_comma` (true/false per column; unset =
automatic: a leading "0," is always decimal, "d,ddd" is read as thousands AND flagged `ambiguous_comma` for review),
`unit_column`+`unit_map` (factor to the target unit; unknown units are flagged, never guessed) or
inline units in cells, `factor`, `valid_min`/`valid_max` + `out_of_range` (flag | set_missing | cap), `below_lod`
(keep_flag default = value cell empty, state `censored_lt`, the limit converted to the target unit in `<field>_limit`;
`keep_text` keeps "<x" verbatim; `half_lod` only if the case's rules say so), `decimals` (else significant digits are
preserved), `case` (upper|lower|title), `map`, `date_formats` (without them: 5-digit spreadsheet serial days are
converted and logged, and a d/m vs m/d ambiguity is flagged `ambiguous_date`), `fix_encoding` (default true: cp1252/latin-1 mojibake
repaired and logged). Numbers written with a short label prefix (e.g. `k=3`) are parsed and the change is logged.
**Cell states:** every numeric column that has any non-value cell gets a `<field>_state` column (value | not_detected
| censored_lt | missing_sentinel | blank | invalid_set_missing | unparsed_text | <your token_meaning label>), so
"not detected", "below limit", "not recorded", "not reported", "invalid" and a true 0 stay distinguishable in the
cleaned table itself; numeric columns contain only numbers, so the table loads directly for downstream statistics.
The quality report recounts the states from the written CSV (self-check).
`row_checks`: cross-field consistency rules (`a <= b <= c`, `x >= 0`; names = cleaned column names) evaluated
after unit conversion; violations are flagged with the values, never "repaired".
**Composite cells** ("a ± b", "a (b-c)", "a (b%)", "a (b)"): add a top-level `split` so they become numeric
columns before cleaning, then give each new column its own rule (units, ranges). Example for a gauge reading
written as "a ± b": `"split": {"reading": {"into": ["value", "uncertainty"]}}`. When a type column says which format
each row uses, give `{"by": "<type column>", "map": {"<code>": ["<field>", ...]}}`. Each split is logged; unmatched
patterns are flagged; fields a row's format does not use get state `not_applicable`. In the cleaned table the split source
column is renamed `<column>_source_text` (it keeps the transcribed text in the source unit); the numeric targets carry
the converted values. A changed unit column gets a `<unit>_source` column with the original unit per row.
`not_applicable` cells are not counted as missing in the quality report (`missing_after` uses applicable rows).
**Arithmetic row checks** are allowed, e.g. `{"expr": "abs(total - (part_a + part_b)) <= 0.5", "why": "rules: parts
sum to the total"}`, optional `"when": {"<column>": "<value>"}`; abs/min/max/round only.
Column names in expressions must be identifiers (use `rename` for names with spaces or symbols).
Unit column: give it `{"type": "keep"}` and put the conversion on the value columns (`unit_column` + `unit_map` +
`unit_to`); do not `map` unit spellings yourself. The kit repairs mojibake in the unit cell, converts the values,
relabels the unit cell to the target unit and logs and counts each step (encoding fix, conversion, relabel) in the
change log and quality report.
Text in a numeric field: an English number word ("seven", "twenty-one") becomes digits (logged, flagged for
confirmation); other text is emptied with state `unparsed_text`, its raw value kept in the change log and snapshot,
so numeric columns always load as numbers.
Dedup: `key` = the real key from the dictionary; records identical after normalisation (case, spaces, units, number
spelling) collapse (logged as a row removal in the change log), conflicting records are all kept and flagged for a
human with the differing fields and both values. Outliers are flagged only, never removed, unless the case rules say so;
for aggregate tables with few rows set `"outliers": {"method": "none"}` and use per-metric ranges instead.
```bash
python3 $S/da.py clean --rules /app/work/rules.json
```
`clean` also writes `tables/<name>_raw_input.<ext>`, a byte-identical copy of the input file (sha256 checked in
`self_checks`), next to the cell-level `_raw_snapshot.csv`.
Then read `tables/<name>_issues.csv` and `tables/<name>_manual_review.csv` (one row per source row needing a human,
all reasons joined); adjust rules where an issue is a rule gap (not a data problem) and rerun with the same name. Do
not tune rules to make issues disappear: unresolvable values stay flagged. An `ambiguous_comma` flag is resolved only
by evidence in the materials (e.g. a documented number format); otherwise it stays for review.

## Step 5 - verify downstream readiness (1-2 calls)
`python3 $S/da.py profile /app/output/tables/<name>.csv` (cleaned table: numeric columns must parse, flags explain
every remaining non-numeric cell) and `python3 $S/da.py reconcile /app/output/tables/<name>_raw_snapshot.csv
/input/<table> --by-position --name raw_vs_input` (snapshot == input). The quality report's `self_checks` must be
PASS (report counts recounted from the written CSV).
If the case asks for a statistic or chart, use the kit (`compare`, `plot`) on the cleaned table; otherwise do not
add analyses (the task excludes modelling and hypothesis testing).

## Contract mapping hints
cleaned table -> path + rows in/out + columns; field rules -> per-field rule + source citation (dictionary / QC rule /
work-order step); quality report -> per-field counts (missing by kind, converted, encoding fixes, out of range,
censored, duplicates) copied from `_quality_report.json`; change log -> path + count + 3-5 representative changes;
exceptions / manual review -> the rows of `_manual_review.csv` with their reasons (path + count + each row). Cell
states -> counts per field from `_quality_report.json` `cell_states` (e.g. "<field>: not_detected <k>, censored_lt <m>").
In report.md add a **work-order compliance** table: each work-order step -> done / how / evidence file.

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

## Step F - finalize (1-2 calls)
Fill `/app/work/answer.json`: one key per `output_contract` field (keep the exact key names; keep `case_id`). Each
value is a compact object or string: the substantive answer (key numbers with units), the evidence files, and
status/uncertainty for that field. Keep it under ~25 KB; long tables stay in files and are referenced by path.
```bash
python3 $S/da.py finalize        # writes result.json, evidence/artifact_manifest.json, rerun.sh, number check
```
`finalize` owns `rerun.sh` and the manifest: do not hand-edit them; after adding or changing a file, run `finalize`
again.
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
