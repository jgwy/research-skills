---
name: experiment-plan-comparator
description: "Required for every 实验方案比较与选择 case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. 实验方案比较与选择 / experiment plan comparison and selection: same fields for every candidate, computed cost/time, weighted score with weight sensitivity, choice with numbered rejection reasons."
---

# 实验方案比较与选择 (experiment plan comparison and selection), experiment-plan-comparator 1.0.0

**Start here.** Read this whole file before any other tool call on the case, then follow the steps in order with the
bundled scripts; do not hand-build the deliverables or write your own generator scripts.

What this adds over a plain answer: Puts every candidate plan on the same fields (goal fit, hard constraints, cost incl. instrument time, labor and rework, time incl. queueing, feasibility now vs in principle, risk, evidence), computes cost/time and a weighted score with weight sensitivity (plan_calc.py), and gives a defensible choice with concrete, numbered rejection reasons. Every item carries an input locator; the finalizer checks sources,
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
3. **Write `/app/work/model.json` (1-2 replies).** Shape: `/skills/weekly-skill/templates/model.template.json`
   (its values are invented placeholders). Encode only what the inputs state, each with its `source` locator:
   - `resources`: every instrument, consumable, service and labor rate of the contract: `unit`, `unit_price`, `status`
     (`available`, `bookable`, `purchase`, `outsource`, `unavailable`), `capacity` (bookable hours or stock),
     `earliest_start_day` / `lead_time_days` (days from plan start), optional `windows` = bookable days
     `[[first_day, last_day], ...]` when the inputs give booking windows (the ledger checks them). A missing price stays out (`unit_price` omitted)
     and goes to `missing_information`, never estimated silently.
   - `parameters`: every finite domain (`values` list, or `min`/`max`/`step`) with unit and source.
   - `constraints`: budget, deadline (same time unit as the steps), capacities, material/safety limits as `expr`
     (e.g. `"temp_C <= 70"`), each with source; `hard: false` only for preferences. Required design elements (a
     control the case or source demands, a minimum number of independent replicates) also go here as `expr` on plan
     `quantities` (e.g. `"n_negative_control_runs >= 1"`, `"n_independent_batches >= 3"`): a plan that does not state
     the quantity fails the requirement, so the ledger verdict reflects missing controls too.
   - A resource's `lead_time_days` delays only the steps whose `uses` list it: attach a purchased item to the first
     step that consumes it, not to an earlier step that does not need it. A turnaround (external analysis) is the
     `wait` of the step that submits the samples.
   - `plans`: one entry per candidate, exactly as written, all with the same step granularity (preparation, queueing, measurement, data work, rework allowance stated in the inputs) so the totals are comparable. If the model gets long, put your own new plan in a second file
     `/app/work/model_final.json` = `{"plans": [...]}` (merged automatically) in a separate reply. Steps: `duration` and `wait` in the model's `time_unit`, `after` (dependencies), `uses`
     (resource + qty in that resource's unit, labor included; a quantity the plan does not state but you need for a
     complete bill gets `"assumed": true, "basis": "<why this number>"`: the ledger labels it and never lets an
     assumed quantity alone create a budget/capacity blocker), `labor`. An amount that follows from the design (per-unit
     amount x number of units, per-item time x items) may be given as `"qty_expr": "<formula>"`; the ledger shows the formula. Price every version on the same bill of
     materials; count each wait once. `params` = the plan's parameter values;
     `quantities` = counts the plan states (samples, replicates, runs).
   - `criteria`: the comparison fields as metrics computed by the ledger (`total_cost`, `makespan`, `labor`) or put in
     each plan's `metrics` (e.g. `throughput_per_day`, `evidence_level` 1-3, `risk_level` 1-3) with a `direction` and a
     `weight`. State the weights and the scoring rule for non-numeric fields in `answer.comparison_fields`. The
     ledger excludes plans that fail a hard constraint before weighting (score n/a; report them as rejected on that
     gate, never as "ranked lower"), scores the rest and tests whether dropping or doubling any one weight flips the
     choice. Set `labor_unit` when labor is counted in another unit than `time_unit`.

4. **Compute (1-3 calls):** `python3 /skills/weekly-skill/scripts/plan_calc.py`
   It prints per plan: total cost with every `qty x unit_price` line, makespan via the dependency chain incl. waits,
   lead times and booking start, capacity overruns, parameter-domain violations (with the nearest allowed value),
   constraint margins and a verdict (feasible / conditional / infeasible); with `criteria` the normalised weighted scores, ranking, winner margin and weight sensitivity. It writes
   `/app/output/plan_ledger.md` and `.csv`, and refreshes `/app/output/result.json` with a PROVISIONAL computed answer
   (so a usable result exists even if the run is cut short). If it reports an error, fix model.json with a small edit
   and re-run (max 2).
   Use these computed numbers everywhere; never re-derive totals by hand. When the case has calendar dates
   (approval meetings, delivery dates, a window end), turn the critical path into dates with
   `python3 /skills/weekly-skill/scripts/exp_dates.py chain <start> "<event>:+Nwd" "<event>:=YYYY-MM-DD" ... --end <date>`. If a computed result contradicts a plan's own
   stated estimate, that is a finding: report both numbers and the cause.
5. **Write the answer in two files (1 reply each).** Shape: `/skills/weekly-skill/templates/answer.template.json`
   (invented example values; keep its keys). `/app/work/answer_1.json` = `summary`, `status`, `comparison_fields`, `plan_matrix`, `choice`, `rejected`, `sensitivity`.
   `/app/work/answer_2.json` = `risks`, `confirmations`, `basis`, `assumptions`, `uncertainty`, `missing_information`, `change_log`, `contract`.
   Every list item carries `source` (input locator such as `draft_B.md L<n>`, `rates.csv L<n>` (file line, header =
   L1), `book.xlsx sheet!R<n>`, `paper.pdf p<n>`,
   `terms.json:$.<list>[<i>]`, or `plan_ledger.md` / `derived: <formula>` for computed values). Add `quote`
   (5-25 words copied exactly) only where a statement rests on a sentence of the source; the finalizer checks it.
   `contract` maps each output_contract field of the case to the section name(s) that answer it (e.g.
   `{"basis_and_risks": ["basis", "risks"]}`), or to a short text for a field no section covers.
   Run `exp_finalize.py --profile compare` once right after answer_1.json (it already yields a valid result.json),
   then write answer_2.json.
6. **Finalize (1 call):** `python3 /skills/weekly-skill/scripts/exp_finalize.py --profile compare`
   It writes `/app/output/result.json` (case_id + every output_contract field + all sections + the computed
   ledger/profile + a verification record), `report.md` (`report.html` with pandoc), and prints ERROR/WARN lines.
7. **Fix and re-run (max 2 rounds).** Fix each ERROR and the source/quote/contract WARNs with small edits to the
   answer files, then run step 6 again. Stop after 2 rounds; remaining issues stay listed in `verification`.
   Make the **last** run `exp_finalize.py --profile compare --render` (adds report.pdf + a PNG preview, ~20 s).
   End with a 3-line summary.

## What a good comparison contains (check before writing)

- `comparison_fields`: fixed before filling: goal fit, hard constraints, performance metric, cost
  (instrument time, consumables, labor, one-off vs per-sample), time (preparation, queueing, measurement, data work,
  rework), feasibility now vs in principle, risk (trigger, consequence size, mitigation), evidence strength; each with
  unit, definition and scoring rule.
- `plan_matrix`: one row per plan x field, same fields for every plan, value + unit + source (ledger or input).
- A step that works on another step's output lists it in `after`, so the
  schedule follows the method's order and the booking windows of the later step.
- `choice`: the selected plan, why (numbers), the conditions it depends on, the fallback plan if a condition fails.
- `rejected`: per rejected plan, the concrete deciding reason(s) with numbers (e.g. "needs 14 instrument days > the
  10-day window"), not a tone of voice.
- `sensitivity`: start from the ledger's **Margins** table of the chosen plan (remaining budget, hours, capacity,
  deadline, and how many extra units of each priced item the budget margin absorbs): each margin is a flip
  threshold. Then what would change the choice (weight changes from the ledger, a price or queue change, a failed
  condition), with the threshold where it flips.
- Infeasible is not the same as risky: an option that breaks a hard constraint is rejected, not down-weighted.

## Rules

- Every number comes from an input (with locator) or from the calculator (ledger). Never invent prices, specs, model
  numbers, measured values, approvals or dates. A threshold or benchmark cites the source value for the same
  material and condition, or shows its formula. Instrument time and consumables count every item measured in that step,
  controls and repeats included. Missing input = a named item in `missing_information` plus a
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
  extracts), `scripts/plan_calc.py` (cost/time/domain/constraint ledger, comparison, grid search), `scripts/exp_dates.py` (dated milestone chains, working/calendar days; plan tasks), `scripts/exp_finalize.py` (merge, verification, report), `scripts/exp_lib.py` (loaders: PyMuPDF
  or poppler `pdftotext` or OCR; openpyxl or a stdlib xlsx reader; scipy for .mat when present).
- `templates/` answer and model shapes (invented values). `README.md`: standalone usage, input/output, method,
  limits, failure handling, maintenance. `examples/` a minimal invented example, labelled as an example.
