# research-data-visualization (dakit 1.0.0)

Skill for **科研数据可视化 / Research data visualisation** cases: `/input/case.json` (case_id, task instruction, output_contract) plus data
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

## Figure toolkit (visualisation)
- Kinds: box, violin, strip, bar, hist, scatter (`--fit pooled|group|both`), line (`--summary` aggregates repeated x),
  heatmap (correlation matrix, diverging scale fixed at -1..1, colour bar, annotated cells when they fit).
- `--summary mean_ci|mean_sd|mean_sem|median_iqr` overlays a stated summary + error bar; `--sig auto` draws pairwise
  brackets with exact adjusted p from the kit's own test (record in `stats/<name>_sig.json`).
- Measured QA on every figure (`<name>_qa.json` -> `export_check`): PNG px + dpi read from the file, PDF font
  embedding and page size, SVG size, smallest drawn font, colour-vision check (CIE76 deltaE under simulated
  protanopia/deuteranopia/tritanopia, Machado et al. 2009, and greyscale L*), layout check (overlapping, clipped or
  data-covering text). CJK labels: an installed CJK font is chosen automatically and missing glyphs are reported.
- Own matplotlib scripts can reuse the checks: `import da; da.setup_fonts(labels); ...; da.figure_qa(fig, files)`.
- Limits: the layout check sees text boxes and point markers, not every overlap a human would notice (e.g. lines
  through labels); the colour check covers the categorical palette, not continuous colour maps.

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


### Source trace and logarithmic axes

For a point or grouped chart, apply only work-order filters and documented deduplication. Choose a log axis only when its interpretation and positive domain suit the scientific question. Every drawn point in `figures/NAME_data.csv` carries the original one-based data-record ordinal (header excluded, or row of the supplied query), even after filtering. `figures/NAME_omissions.csv` enumerates filter failures, duplicate occurrences, missing/invalid records and points outside the chosen axis domain. The plotted summary and sample counts use the same eligible points. For scientifically meaningful zeros, display an appropriate linear or complementary panel. If no points survive, use the diagnostic and identify the interval or data needed.

## Gaps in a measured series

For `plot --kind line`, an explicit missing measurement at a recorded x value now breaks its series. A valid replicate at that same x preserves the connection. For a documented expected spacing, set `--max-gap` in source x units to also break across completely absent intervals. The figure’s data CSV records one segment ID per plotted point, and its omissions file records the excluded input rows. Use scatter plots for irregular observations with no justified connecting path.
