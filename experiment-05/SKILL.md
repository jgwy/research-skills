---
name: experiment-result-interpreter
description: "Required for every 实验结果解释与异常分析 case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. 实验结果解释与异常分析 / experimental result interpretation and anomaly analysis: computed trends, outliers with stated thresholds, ranked causes with supporting/excluding evidence, executable checks and next experiments, file/row locators."
---

# 实验结果解释与异常分析 (experimental result interpretation and anomaly analysis), experiment-result-interpreter 1.0.0

**Start here.** Read this whole file before any other tool call on the case, then follow the steps in order with the
bundled scripts; do not hand-build the deliverables or write your own generator scripts.

What this adds over a plain answer: Interprets actual result files (raw curves, workbooks, scripts, papers): computed trends with fit statistics, anomalies with stated thresholds and deviation size (data_profile.py), ranked candidate causes with supporting and excluding evidence, verification steps a second person can execute, and next experiments; every statement points to its file, sheet, row or column; nothing is fabricated. Every item carries an input locator; the finalizer checks sources,
verbatim quotes and the contract fields, and writes a verification record.

## Hard limits of this run

- 64 model requests, 900 s, 16,384 tokens per reply **including reasoning**. A reply that hits the cap ends the run:
  think briefly, then write. Keep every reply below ~6,000 tokens; never write two work files in one reply.
- Long tool output is cut and bash calls are time-limited; keep both short.
- Do not use subagents. Use only the /input materials; do not call web search or external APIs unless the case explicitly
  provides an endpoint. Do not read the scripts' source.
- Target: 18-35 requests and under 600 s. A contract-complete draft `result.json` exists from step 1 on; every later
  step improves it. If time is short, finalize what you have: a partial result that names its limits beats none.
- Keep replies short. Keep each written file small: at most ~150 lines of JSON per
  reply. Run `date -u` in your first command and again before writing the answer; if more than 9 minutes have passed
  by then, write compact answer files (the essential items only) and finalize at once.

SKILL_DIR = `/skills/weekly-skill` (read-only). Work in `/app/work`; deliverables go to `/app/output`.

## Steps

1. **Prepare (1 call).**
   `python3 /skills/weekly-skill/scripts/exp_prepare.py --input /input --work /app/work --out /app/output`
   It finds case.json, prints the output_contract fields, the instruction and every file (PDF/DOCX/XLSX/CSV/JSON/MD/MAT)
   with a preview, extracts each to `/app/work/extract/<file>.txt` with locators (`=== pN ===` pages, `L<n>` lines,
   `<sheet>!R<n>` rows) and tables to `/app/work/tables/*.csv`, and writes a draft `/app/output/result.json`.
   If the summary was cut: `cat /app/work/inventory.md`. A WARN line names files that were listed but not extracted: read
   those you need from /input yourself.
2. **Read the materials (1 call per file; at most ~12 calls).** `cat /app/work/extract/<file>.txt` for every short file
   (plans, contracts, price lists, domains, rules, notes). For a long paper use
   `python3 /skills/weekly-skill/scripts/exp_find.py "keyword|other" --file <name>` and
   `python3 /skills/weekly-skill/scripts/exp_find.py --page <name> 3`, and read the methods/results parts that the case
   depends on. Read the actual files; never assume content from a file name or label. Note the locator of every number
   you will use (file + page/line/row/JSON path).
3. **Compute before you interpret (2-6 calls).** `python3 /skills/weekly-skill/scripts/data_profile.py ...`
   - Many raw curve files (one per specimen/run): `data_profile.py traces "/input/<dir>/*.csv" --x-col 0 --y-col 1
     --group-regex "^(<group-prefix>)" --meta /app/work/tables/<workbook>__<sheet>.csv --meta-key <specimen-id column>`
     (`--meta` whenever a sample/specimen sheet exists). When the inputs (a provided script or protocol) define a
     per-specimen quantity from trace features and recorded dimensions, compute it for every trace with
     `--derive "NAME=EXPR"` (repeatable; feature and meta column names, e.g. `"r=area/x_max"`): derived values get
     group statistics, outliers and within-group level comparisons, so group trends are reported in the quantity the
     source uses. Read its **KEY FLAGS** block first (also SIGN-INVERTED, DUPLICATE records, X-DISCONTINUITY): SATURATION/CLIPPING
     (consecutive points at the maximum: over-range, the peak and everything after it are lower bounds, not values),
     TOE/SLACK (late load pick-up: initial features shifted), META listed-but-missing traces (a missing record, never
     an anomaly of the data you have), META UNIT-SCALE suspects (a recorded dimension or value off by 10/100/1000/25.4/60/7/24:
     recompute the derived quantity both ways and say which is consistent with the group), and metadata levels
     (batch, operator, date, instrument, channel) compared WITHIN each group. Then the per-trace features (peak, position of peak, initial slope, area, drop after
     peak, largest single-point jump `max_step` with its sign and position) and outliers per group; the per-trace table
     is `/app/work/trace_features.csv`. A strong `max_step_pct_of_peak` outlier means a discontinuity in the record
     (slip, re-seating, acquisition glitch, spliced file): open that trace around `x_at_max_step`
     (`exp_find.py --show <file> --from N`), describe the segments before/after, and never treat a peak or slope from
     a broken record as a valid measurement. `ratio_to_group_median_before_jump` / `_after_jump` compare the trace
     point by point with its group's median curve: ~constant ratio != 1 before and ~1 after = one segment scaled by
     that factor; equal ratios before and after = the whole
     specimen differs (geometry/material); ratio ~1 before with a jump = a level shift.
   - For each candidate cause, compute what it predicts with the protocol formula (e.g. a recorded quantity that enters
     as a power) and check it against BOTH segments/metrics before ranking it. Workbook sheets are already CSV
     in `/app/work/tables/` (one file per sheet): a workbook with one sheet per trace works with the same command.
   - A table: `data_profile.py table /app/work/tables/<file>.csv --group <col> --x <col> --y <col1,col2> --id <col>`
     gives per-column and per-group statistics, CV, outliers (rule printed), trend fits (slope, R2, p, Spearman,
     plateau/turning hints) and residual flags. Use `--where col=value` to subset. Title and unit rows above the
     data are detected (header becomes "name (unit)"). Replicates stored side by side (one column per replicate):
     add `--rep-cols "<c1>,<c2>,<c3>"` to flag a replicate far from its own row's median. First-order kinetics
     (decay/degradation): add `--log-y` (slope of ln y = -k; derived quantities such as time to a limit then come
     from k with the formula written out). Run it once per sheet/condition that matters.
   - Before pooling sheets or files: check that the units of x and y agree across sheets; convert with the factor written out, or keep them apart and say so.
     `table` prints UNIT-SCALE suspects (single values off by a common unit factor).
   - Instrument limits (over-range / saturation): a value at or above a stated measuring range or capacity is a
     saturated reading, not an outlier of the sample; report it as `beyond_range` with the limit and its locator, and
     keep it out of headline statistics (sensitivity with and without it).
   - Recompute the source's own derived numbers (rate constants, shelf-life/t90, means, moduli, scores) from the raw
     data with the formula the source states, and report agreement or the size of the disagreement with both locators.
     A claim in a paper or summary sheet that the data do not support is a finding (`conflicts`), not something to copy.
   - Tolerance/acceptance limits from a protocol: `data_profile.py spec <csv> --col <col> --min X --max Y --id <col>`
     (inclusive: a value equal to the limit passes). Make every in/out-of-tolerance
     statement from this output.
   - Paired comparison (e.g. two estimators over the same splits): `data_profile.py compare <csv> --a <col> --b <col> --pair <col>`.
   - Scripts provided with the data (MATLAB/Python): read them to learn the intended formula, units and thresholds;
     re-compute derived quantities (e.g. a modulus from a slope and specimen dimensions) with a short Python one-off
     in /app/work and keep that script as an output (`/app/output/recompute.py`).
   - Computational experiment (code/config + data, e.g. several splits x several estimators): check what is installed
     (`python3 -c "import sklearn, numpy"`), run the provided procedure as specified (same splits, seeds, metrics);
     a job longer than ~50 s goes in the background (`nohup python3 run.py > /app/work/run.log 2>&1 &`) and is polled.
     Save per-split/per-condition results to `/app/output/<name>_results.csv`, then use `data_profile.py compare` or
     `table`. Report which settings were specified by the case and which you had to choose.
   - If a computation needs software that is absent, say so; never type in numbers that were not computed.
   Outlier severity: `strong` (|robust z| > 3.5 and outside 3xIQR), `moderate` (one of the two), `watch` (only outside
   1.5xIQR; normally within expected variation). Do not call a `watch` item an anomaly without other evidence.
4. **Write the answer in two files (1 reply each).** Shape: `/skills/weekly-skill/templates/answer.template.json`
   (invented example values; keep its keys). `/app/work/answer_1.json` = `summary`, `status`, `data_overview`,
   `trends`, `anomalies`, `conflicts`. `/app/work/answer_2.json` = `causes`, `verification_steps`, `next_experiments`,
   `six_elements`, `risks`, `confirmations`, `assumptions`, `uncertainty`, `missing_information`, `unexplained`,
   `change_log`, `contract`.
   Every item carries `source` (file + sheet/row/column, trace file name, `data_profile.md`, or `derived: <formula>`).
   Add `quote` (5-25 words copied exactly) only for statements resting on a sentence of a paper or note.
   `contract` maps each output_contract field to the section name(s) that answer it.
5. **Finalize (1 call):** `python3 /skills/weekly-skill/scripts/exp_finalize.py --profile interpret`
   It writes `/app/output/result.json` (case_id + every output_contract field + sections + computed profile +
   verification record), `report.md` (`report.html` with pandoc), and prints ERROR/WARN lines.
6. **Fix and re-run (max 2 rounds)** with small edits; make the last run `exp_finalize.py --profile interpret --render`
   (adds report.pdf + a PNG preview); then end with a 3-line summary.

## What a good interpretation contains (check before writing)

- `data_overview`: what was measured (files, groups, n per group, units, method), what is missing or unreadable.
- `trends`: direction and size with numbers (group means +/- SD, difference and % change, slope with R2/p), the
  comparison basis (control group, baseline, replicate), and the method; a trend is not a list of readings.
- `anomalies`: the item (specimen/run/well/time point/batch), the metric, its value, the threshold or rule, the
  deviation (robust z, % from the group median), severity, and whether it sits in one group, batch, operator or date.
  Normal scatter is not an anomaly.
- `conflicts`: every place where a stated result (paper text, summary sheet, an earlier record, starting conclusion)
  disagrees with what the data give when recomputed: both values, both locators, the formula, and which one the data
  support. Empty list only after the source's main derived numbers were actually recomputed.
- `causes`: per anomaly or unexpected trend, 2-4 candidates ranked by evidence: supporting evidence, excluding
  evidence (what was checked and argues against it), what remains untested; label correlation vs cause.
  Test each candidate quantitatively before ranking it: compute what the cause predicts (e.g. how a recorded
  dimension enters the formula, the expected size of a drift) and compare with the observed deviation; a candidate
  that predicts the wrong direction or size is excluded or demoted. Never use the group's own value to "confirm" a
  cause (circular).
- Headline statistics: all units included; any exclusion is a separately labelled sensitivity result (with n).
  Each mean says whether flagged items are in or out (n given), and every output file (summary, trends, CSVs,
  report) carries the same headline numbers; regenerate a CSV after changing an exclusion.
  Batch/operator/date effects are compared within each treatment group, never pooled across treatments.
  Check recorded metadata first (dimensions, batch, operator, date, instrument log, calibration, units, script settings).
- `verification_steps`: executable by a second person: which file/sheet/row/column to open, what to recompute, what
  result would confirm or exclude the cause.
- `next_experiments`: concrete changes (added control, replicates n, denser sampling, parameter range), why, and
  what result would decide the question.
- `unexplained`: what the data show that no candidate cause explains, and what the inputs cannot decide.
- `six_elements`: link the conclusions to hypothesis/variables, controls, equipment/material batch, time/cost,
  parameter range and risk, saying where the inputs are silent.
- Retain the source's ambiguities (units, method, threshold) as named uncertainties; never resolve them by guessing.

## Rules

- Every number comes from an input (with locator) or from the calculator (ledger). Never invent prices, specs, model
  numbers, measured values, approvals or dates. Missing input = a named item in `missing_information` plus a
  confirmation item; the plan says what is missing instead of filling it.
- The contract's prices, bookings and scenarios are planning inputs, not vendor quotes, real bookings or approvals:
  say so once in `assumptions`, and never present an unconfirmed booking, safety or ethics status as a fact.
- "Not written in the plan" is never "satisfied". A requirement the inputs do not settle is `not_stated` or
  `cannot_determine`, with what would settle it.
- Separate measured/stated facts, computed values and your own inferences (`basis`: `source`, `computed`, `inference`).
- Keep units exactly as the inputs give them; convert only with the factor written out.
- Status is honest: `complete` only when every contract field is answered from the inputs; otherwise `partial`
  with the reason, or `blocked` when a hard constraint cannot be met by any option (then give the closest option and
  what would have to change).

## Files

- `scripts/exp_prepare.py` (inventory, extraction with locators, draft result), `scripts/exp_find.py` (search/show
  extracts), `scripts/data_profile.py` (statistics, trends, outliers, trace features with saturation/toe flags,
  metadata join with within-group level comparison, unit-scale suspects, paired comparison, tolerance check),
  `scripts/exp_finalize.py` (merge, verification, report), `scripts/exp_lib.py` (loaders: PyMuPDF
  or poppler `pdftotext` or OCR; openpyxl or a stdlib xlsx reader; scipy for .mat when present).
- `templates/` answer and model shapes (invented values). `README.md`: standalone usage, input/output, method,
  limits, failure handling, maintenance. `examples/` a minimal invented example, labelled as an example.
