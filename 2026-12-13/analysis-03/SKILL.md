---
name: research-data-visualization
description: "Required for every 科研数据可视化 case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Publication-grade figures (chart choice incl. heatmaps and summary/error-bar overlays, colour-blind and greyscale-safe encoding, significance marks from real tests, captions generated from what is drawn, SVG/PDF/600-dpi PNG at journal column width, CJK fonts) with a per-point data trace, measured export/colour/layout QA and reproducible commands."
---

## Deliver the visible observations

For numeric series and scatter plots, take the axis domain from the complete, eligible point table, interval endpoints and required tick values. On a logarithmic scale use positive values and transformed-space margins. A required tick is part of the domain even if no point lands on it. The native `da.py plot` accepts `--xticks` and `--yticks` as comma-separated data coordinates.

For a custom Matplotlib script, make your final save call to `da.figure_qa(fig, [pdf_path, png_path], required_ticks={0:{"x": requested_x_ticks, "y": requested_y_ticks}})` **after writing both files**; use actual saved paths and derive the tick lists from the input. Omit an axis when the user permits automatic ticks. Optional xlabels and ylabels preserve required display text. The routine expands clipped linear/log ranges around the actual plotted series, error-bar endpoints and fixed ticks, then re-exports under the original filenames and PNG density. For a deliberately cropped detail use `preserve_crop=True` (or the explicitly cropped axes). Recheck the returned visible_data section: drawn centres inside each panel, matching coloured marker glyphs in that PDF and fixed numeric labels found near their correct rendered positions. Record any unreadable/rasterized or unconfirmed glyphs for visual inspection in the handoff. Save the final report and deliver the checked files together.


## Gaps in a measured series

For `plot --kind line`, an explicit missing measurement at a recorded x value now breaks its series. A valid replicate at that same x preserves the connection. For a documented expected spacing, set `--max-gap` in source x units to also break across completely absent intervals. The figure’s data CSV records one segment ID per plotted point, and its omissions file records the excluded input rows. Use scatter plots for irregular observations with no justified connecting path.


# 科研数据可视化 (Research data visualisation) - dakit skill

Start here: run step 1 now. This skill turns one case (`/input/case.json` + materials under `/input`) into verifiable
deliverables under `/app/output` and a contract-complete `/app/output/result.json`. All numbers come from the bundled
kit (`scripts/da.py`, stdlib-only, uses numpy/scipy/matplotlib when present), completed kit steps are logged, and the run
ends with a check that lists the numbers you wrote that match no computed value.

### Source trace and logarithmic axes

For a point or grouped chart, apply only work-order filters and documented deduplication. Choose a log axis only when its interpretation and positive domain suit the scientific question. Every drawn point in `figures/NAME_data.csv` carries the original one-based data-record ordinal (header excluded, or row of the supplied query), even after filtering. `figures/NAME_omissions.csv` enumerates filter failures, duplicate occurrences, missing/invalid records and points outside the chosen axis domain. The plotted summary and sample counts use the same eligible points. For scientifically meaningful zeros, display an appropriate linear or complementary panel. If no points survive, use the diagnostic and identify the interval or data needed.

## Ground rules (budget: 64 model requests, 900 s, 16k tokens per reply; bash calls are time-limited)
- Work alone: no subagents, no web search, no external APIs. Use only `/input` materials (and the case's own
  endpoint if it explicitly gives one). Facts not in the materials are "not provided", never invented.
- Aim for about 25-40 tool calls (hard cap 64 model requests: past 45 stop polishing and finalize). Batch shell
  commands with `&&`. Draw with kit commands; write your own plotting code only for a chart the kit lacks. Never print a whole data file (long output is cut);
  the kit prints compact summaries and writes full results to files.
- Never modify `/input`. Never impute, delete or "fix" values without a stated rule; keep raw values next to cleaned
  ones. Missing, not-detected/below-limit, sentinel codes, invalid and true zero are different things.
- Time: every kit command ends with `[dakit] N s since start`. Past ~420 s skip optional extras; past ~600 s go
  straight to step R/F. Run a first `finalize` as soon as the main results and a short report exist, then improve.
- Think briefly per step: when a value is ambiguous, let the kit flag it for
  manual review and move on instead of reasoning it out at length; record the doubt in the exceptions.
- Safety net: after every `plot` / `figure` the kit fills still-PENDING contract fields of `answer.json`/`result.json` with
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

## Step 2 - read the materials (1-3 calls)
`cat` the data dictionary, rules, work order, schema notes and any instruction text in full (`head -c 6000` for long
ones). Note per field: meaning, type, unit, allowed range, missing codes, keys, and what the case asks for exactly.
Read the case instruction literally: every requested item becomes a row in your coverage table (step R).

## Step 3 - profile and decide (2 calls)
- `python3 $S/da.py profile /input/<data>` (and `schema` / `reconcile` if a database is given) - know n per group,
  missing, outliers and duplicates before drawing; state how each is handled in the caption or the notes.
- Classify the data and the message, then choose the chart from this table and record the choice and rejected types:
| purpose | data | recommended | avoid (and why) |
|---|---|---|---|
| compare groups | continuous by category | box + jittered points, violin + points, strip (small n) | bar of means without points (hides distribution), pie (angles), 3-D |
| distribution | one continuous | histogram (Freedman-Diaconis bins), box/violin | line chart, pie |
| relation | two continuous | scatter (+ OLS line only if linear and stated), log axis for multiplicative ranges | dual y-axes, connecting unordered points |
| trend | ordered x / time | line with markers | bars for continuous time |
| composition | parts of a whole, few categories | stacked bar (100%) | pie with many slices, donut |
| many variables | correlation / matrix | heatmap (`--kind heatmap`), diverging scale fixed at -1..1 centred at 0, annotated cells, colour bar | rainbow/jet colour maps, unfixed colour limits |
| repeated x | several observations per x (e.g. doses, time points) | `--kind line --summary median_iqr|mean_ci` (faint raw points + summary per x) | connecting raw points in x order |
- Encoding: position first; colour = Okabe-Ito colour-blind-safe palette, redundantly encoded by marker shape or hatch
  so the figure survives greyscale; <= 8 categories per panel (facet otherwise); start bar axes at zero; log scales
  labelled as log; units in every axis label; n per group in tick labels or legend.

## Step 4 - draw (usually one multi-panel figure, or 2-3 single figures)
Single figure:
```bash
python3 $S/da.py plot --kind box --data D --y Y --group G --unit "mm" --ylabel "Shell thickness (mm)" --xlabel "Population" --name fig1_compare
python3 $S/da.py plot --kind scatter --data D --x X --y Y --group G --fit group --ylabel "Y (unit)" --xlabel "X (unit)" --name fig2_relation
python3 $S/da.py plot --kind strip --data D --y Y --group G --summary mean_ci --sig auto --ylabel "Shell thickness (mm)" --name fig3_marks
python3 $S/da.py plot --kind heatmap --data D --cols a,b,c,d --labels "A,B,C,D" --width double --name fig4_corr
python3 $S/da.py plot --kind line --data D --x DOSE --y Y --summary median_iqr --logx --ylabel "Y (unit)" --xlabel "Dose (unit, log scale)" --name fig5_trend
```
- `--summary mean_ci|mean_sd|mean_sem|median_iqr` (box/strip/violin): a black diamond + error bar beside each group;
  the definition goes into `drawn:` and the caption automatically. For `line`, repeated x values are aggregated.
- `--sig auto`: runs the kit's comparison (assumption checks, automatic test choice, Holm / Tukey / Games-Howell /
  Dunn post hoc) on exactly the plotted groups and draws one bracket per pair with the exact adjusted p (no stars);
  the test record is `stats/<name>_sig.json`. Use it only when the case asks for significance marks.
- `--kind heatmap --cols ... [--method spearman] [--vmin --vmax]`: correlation matrix, pairwise-complete n in the
  data trace, matrix in `_summary.csv`; cells are annotated only when labels fit at >= 6 pt (else stated).
- `--logx` on `line` labels the observed x values that fit without touching; the others become minor ticks.
`--fit pooled` draws one dashed OLS line over all points, `--fit group` one solid line per group, `--fit both` both.
When groups differ strongly, a pooled line can mislead (Simpson-type pattern): prefer `group` or `both` and report the
pooled and within-group r (printed in `drawn:`).
Multi-panel figure at one column width (panel letters a, b, ...; one shared legend above the panels): write
`/app/work/fig_spec.json` and run `python3 $S/da.py figure --spec /app/work/fig_spec.json`:
```json
{"name": "fig1", "width": "single", "aspect": 0.6,
 "panels": [{"kind": "box", "data": "/input/data.csv", "y": "y_col", "group": "g_col", "ylabel": "Y (unit)", "xlabel": "Group"},
            {"kind": "scatter", "data": "/input/data.csv", "x": "x_col", "y": "y_col", "group": "g_col", "fit": "group",
             "ylabel": "Y (unit)", "xlabel": "X (unit)"}]}
```
Layout: `"ncols": 2` gives a grid; `"mosaic": "AB;CC"` lets a panel span columns or rows
(letters A, B, C... = panels in order, '.' = empty cell). Keep the whole canvas within a journal page (double width: height <= ~200 mm;
the kit warns above 235 mm) and keep tick labels short (units for long names go in the caption). A panel that needs
more width gets its own row; heatmap cells get 7 pt coefficient labels only when they are >= 6 mm after layout (stated in `drawn:`).
Defaults: single-column width 89 mm (`double` = 183 mm), fixed canvas (the saved size equals the declared width),
7-8 pt fonts (min 7 pt in single plots), 600 dpi PNG + vector SVG/PDF, TrueType fonts embedded, Okabe-Ito colours
plus marker shapes (greyscale-safe; no hatching that could be mistaken for data). Chinese (CJK) labels are allowed:
the kit picks an installed CJK font (Noto Sans CJK, WenQuanYi, SimHei, ...) and reports missing glyphs; if none is
installed it warns, and you switch to English labels with the Chinese terms in the caption.
**Measured QA printed by every plot/figure call** (also in `<name>_qa.json` -> `export_check`): PNG pixels and dpi
read from the file, PDF fonts embedded (TrueType/Type 3 count) and page size in mm, SVG size, the smallest font
actually drawn, a colour-vision check (CIE76 deltaE of the used colours under simulated protan/deutan/tritan vision
and in greyscale) and a **layout check** (overlapping texts, text drawn over data points, clipped text).
`layout: FIX ...` means the figure has a visible defect: change width/aspect/ncols/labels and redraw (one retry), or
report it honestly. Copy these measured values into the export QA table instead of restating defaults.
**Own matplotlib code** (only for a chart type the kit lacks): in your script `sys.path.insert(0, S)`, `import da`,
call `da.setup_fonts([all label strings])` before plotting and `da.figure_qa(fig, [saved files])` after saving; it
prints the same measured export/layout verdict. Keep one script, run it with `da.py run --name fig_x -- python3 ...`. Each call writes the figure files,
`<name>_data.csv` (every plotted mark -> source row), `<name>_summary.csv` (n, mean, SD, SEM, CI, median,
quartiles per group), `<name>_qa.json` and a caption generated from what was actually drawn (`drawn_elements`).
**Final captions are yours, in the language of the case**: the generated caption is an English fact list, not the
deliverable. Write one self-contained caption per figure (title sentence; per panel: what each mark/line/bar is, error
bar definition, n per group, colour-scale range for heatmaps, test + correction + exact p for brackets, units, data
source/version, excluded rows) and pass it as `"caption"` in the spec / `--caption`. Labels carry units wherever the
dictionary gives them (heatmap `--labels` too, e.g. "Name (mg/L)"); if the materials state no unit, say so; never
invent one.
Colours, marker colours and line styles named in a caption must be the ones `drawn:` reports (group colours are
Okabe-Ito per group; only summary diamonds/brackets are black). In-panel legends are moved to a corner free of data
(or above the panel) automatically. Legends are titled with the group column (`--legend-title` to rename it). Every file a caption or report names must
exist: copy paths from the kit output, never invent them.
**Captions must describe only what is drawn**: start from the generated caption, then add context (units, data version,
excluded rows, test results) with `--caption` / `"caption"`; never mention lines, marks or panels that `drawn:` does
not list. Significance marks are drawn only with `--sig auto` (from the kit's own tests); never hand-draw marks or stars
for tests you did not run.
Verify figures through `drawn:`, the QA json and the summary csv, not by eye.

## Step 5 - export QA (in report.md)
A table per figure, every value copied from `export_check` / `colour_check` / `layout` in the QA json (measured, not
assumed): file formats, width x height (mm), PNG px + dpi, PDF fonts embedded, minimum font size drawn, colour-vision
and greyscale deltaE, layout verdict, rows plotted vs rows in data (`check_rows`), error-bar definition, caption present. Mention what a journal would still need
(e.g. final panel lettering when figures are combined) instead of claiming "submission ready" without checks.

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
