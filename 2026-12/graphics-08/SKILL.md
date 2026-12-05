---
name: sample-count-error-bars
description: "Required for every sample-count / error-bar plotting case (/input/case.json): read this SKILL.md first. Recounts n at the independent-unit level, computes SD, SEM or 95% CI correctly, redraws the figure with per-unit dots and n labels, and writes every output_contract file plus result.json with two scripts."
---

# Sample counts and error bars: start here

The model in this harness cannot look at images. Never call read_image or try to inspect a draft PNG visually;
work from the data files, the case text and the scripts below. Aim to have every contract file written within the
first ~8 tool calls, then refine.

## Workflow (do these in order)

1. Read `/input/case.json` (output_contract, output_root) and `/input/task.md` (or the case's task text), then
   every data/design/log file it names (`cat` small files). Note: requested statistic (SD / SEM / 95% CI), chart
   type, group order, figure formats and size, table column names, language of labels.
2. Probe each CSV: `python3 /skills/weekly-skill/scripts/unit_stats.py DATA.csv --probe`
   (columns, distinct counts, missing values, flag values).
3. Decide the **independent unit** (what one n is): the unit named by the design/task (animal, donor, patient,
   culture, litter, specimen, subject, independent experiment...). Wells, cells, fields, slices, images, lanes,
   repeated reads and technical replicates are observations *inside* a unit; they never add to n.
   If the task does not name it, take it from the design/sampling notes: the unit is the level to which the
   treatment was independently assigned or that was independently prepared/sampled (animal, cage, culture,
   specimen, day), not the level that was merely measured several times.
   If unit IDs are only unique within another column (labels restart per cage/plate/centre), add
   `--unit-context CAGE_COL` (the key becomes cage/animal). With an intermediate level (cells within a field within
   an animal; repeated reads within a slice within a donor) add `--nest FIELD_COL` so the finer level is averaged first.
4. Run one command that writes the tables, ledger and figure(s) (paths under `/app/output`):
   ```bash
   S=/skills/weekly-skill/scripts
   python3 $S/unit_stats.py /input/DATA.csv --group GROUP_COL --unit UNIT_COL --value VALUE_COL \
     --keep QC_COL=ok --within mean --error sd --order G1 G2 G3 --kind bar \
     --ylabel "Response (unit)" --unit-label animal \
     --group-table /app/output/stats.csv --group-cols "arm=group,n_units=n,n_obs_used=n_obs,mean_value=mean,sd_value=sd,sem_value=sem" \
     --unit-table /app/work/unit_values.csv --unit-cols "group=group,unit=unit,value=value,n_obs=n_obs" \
     --ledger /app/work/ledger.json --figure /app/output/figure.png /app/output/figure.pdf
   ```
   - Counts / proportions per unit: `--count NUM_COL DEN_COL` (sums numerator and denominator inside each unit,
     value = 100*num/den; `--scale 1` for a fraction). A unit with 0 events is valid data and stays in.
   - Paired / repeated design (same unit measured in two conditions): `--kind points --paired --contrast FIRST SECOND
     --contrast-error ci95 --contrast-panel` (lines only join units present in both; unmatched units drawn hollow;
     the difference panel uses within-unit differences of complete pairs).
   - `--keep COL=v1|v2` keeps only rows with those flag values; others are logged as excluded. Empty / NA values are
     missing (never zero) and are logged. Exclusions appear in the printed log and the ledger.
   - Table fields for `--group-cols`/`--unit-cols` (`out_name=field`): group unit value n n_obs mean sd sem ci95_low
     ci95_high err_low err_high median min max numerator denominator n_sub; the unit table can also list each ID
     column by its source name (e.g. `cage,animal`). Use the exact column names the case asks for.
   - Language: write the caption, axis labels and panel titles in the case's language (Chinese task text ->
     Chinese `--caption`, `--ylabel`, `--contrast-ylabel`; CJK fonts are picked automatically). Keep group names as in
     the data unless the case gives display names (`--label`).
   - Figure options: `--width-cm 8.5` (font size scales with width unless `--font-size` is given), `--height-cm`, `--ylim 0 100`, `--label GROUP=Display`, `--panel-titles`,
     `--caption "..."` (default caption states dots, centre, error-bar definition and n per group), `--cjk` for
     Chinese labels, `--colors`, `--dpi`. Extra formats: list more paths after `--figure` (.svg/.pdf/.tif).
5. Put only the requested files in `/app/output` (extra tables, ledgers and scratch go to `/app/work`). Write any other requested files (notes.md, summary.json, methods text) from the printed numbers / ledger. Use
   the exact numbers the script printed; do not retype from memory. For a JSON summary, load `/app/work/ledger.json`
   in a short Python snippet and pick fields; keep one clean structure (no duplicated keys), name the difference
   direction, the CI method (t, df) and the unmatched/excluded unit IDs.
6. `python3 /skills/weekly-skill/scripts/finish.py` writes `/app/output/result.json` (`case_id` + every
   output_contract key with its file name) and checks that each file exists and is non-empty; fix anything it
   reports. If the contract asks for non-path values, add `--extra key=value`.
7. Copy the exact command lines you ran into notes.md (or a `reproduce.sh` if the case allows extra files) so the
   figure is reproducible from `/input`.

If the script does not fit (several panels with different designs, a model-based estimate, non-CSV input), still use
it per panel for the numbers (`--ledger` only) and draw with a short matplotlib script saved in `/app/output` or
`/app/work`.

## Statistics rules

- n per group = number of independent units with a usable value in that group. Report it per group (groups may
  differ). Report also how many technical observations were used if the case asks.
- First reduce technical observations to one value per unit (mean unless the case says sum/median; for counts,
  pool numerator and denominator within the unit), then compute the group statistics on the unit values.
- SD = sample SD (n−1). SEM = SD/√n. 95% CI = mean ± t(0.975, n−1)·SEM. For n = 1 no SD/SEM/CI: plot the point,
  state n = 1. Never infer the error type from bar height; state it in the legend/caption.
- Paired designs: the uncertainty of a change comes from the within-unit differences of complete pairs (paired n),
  not from two independent group SDs. Never connect points by row order.
- Do not add p-values, stars or significance brackets unless the case supplies the test or explicitly asks for one
  with a specified analysis.
- Keep data unchanged: no smoothing, no imputation, no dropping of valid zero or extreme values; only exclusions the
  case/design states (QC flags, lost samples), and record each one.

## Figure checklist (verify from the script output, not by viewing the image)

- Requested chart type, group order and labels; one dot per independent unit on top of the bar/centre line.
- "n = k" under every group; caption/legend says what a dot is, what the bar/line is, what the error bar is, and
  what n counts.
- Y label with units; bars start at 0 (the script expands for negative values); fixed axis range if asked.
- Requested formats and size; vector formats keep text editable (the script sets svg.fonttype none, pdf fonttype 42).

## notes.md / review text (when requested)

Short and specific: what the draft did wrong (e.g. n counted cells/fields/wells instead of units; SEM labelled
as SD; pairs ignored), the unit definition, the reduction within units, the error-bar formula, every exclusion or
missing value with its ID and reason, unequal n, and the command that reproduces the figure.
