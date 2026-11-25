---
name: experiment-parameter-optimizer
description: "Required for every 实验参数优化建议 case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. 实验参数优化建议 / bounded experiment parameter optimization: feasible-grid enumeration under equipment/material limits, response from the case's own data, cost-response trade-off, sequential search and stopping rule."
---

# 实验参数优化建议 (bounded experiment parameter optimization), experiment-parameter-optimizer 1.0.0

**Start here.** Read this whole file before any other tool call on the case, then follow the steps in order with the
bundled scripts; do not hand-build the deliverables or write your own generator scripts.

What this adds over a plain answer: Recommends executable parameter values inside finite, constraint-checked domains: enumerates the feasible grid (plan_calc.py search), predicts the response from the case's own history or stated relations with disclosed uncertainty, weighs response against run cost and time (Pareto front), proposes a sequential search with a stopping rule, and flags conflicts (no feasible point, limits that contradict the goal). Every item carries an input locator; the finalizer checks sources,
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
3. **Write `/app/work/model.json` (2-3 replies).** Reply A: `model.json` with `resources`, `parameters`,
   `constraints` (no plans). Reply B: `/app/work/model_candidates.json` = `{"plans": [...]}` (merged
   automatically). Short replies are faster than one long one; do not deliberate at length before writing. Shape: `/skills/weekly-skill/templates/model.template.json`
   (its values are invented placeholders). Encode only what the inputs state, each with its `source` locator:
   - `resources`: every instrument, consumable, service and labor rate of the contract: `unit`, `unit_price`, `status`
     (`available`, `bookable`, `purchase`, `outsource`, `unavailable`), `capacity` (bookable hours or stock),
     `earliest_start_day` / `lead_time_days` (days from plan start), and `windows` = bookable days as
     `[[first_day, last_day], ...]` (day 1 = plan start, inclusive) when the inputs give booking windows or free slots:
     the ledger then moves each step that uses the resource into a window (CONDITION) or reports that no window fits
     or that a version's stated start lies outside every window (PROBLEM). A missing price stays out (`unit_price`
     omitted) and goes to `missing_information`, never estimated silently.
   - `parameters`: every finite domain (`values` list, or `min`/`max`/`step`) with unit and source.
   - `constraints`: budget, deadline (same time unit as the steps), capacities, material/safety limits as `expr`
     (e.g. `"temp_C <= 70"`), each with source; `hard: false` only for preferences. Required design elements (a
     control the case or source demands, a minimum number of independent replicates) also go here as `expr` on plan
     `quantities` (e.g. `"n_negative_control_runs >= 1"`, `"n_independent_batches >= 3"`): a plan that does not state
     the quantity fails the requirement, so the ledger verdict reflects missing controls too.
   - Derived quantities: a consumable or instrument amount that follows from the design (per-unit amount x number
     of units, per-item time x number of items, packs rounded up with `ceil`) goes into `uses` as
     `"qty_expr": "<formula>"` (numbers, `ceil`, and the plan's `params`/`quantities` names) instead of a hand-typed
     `qty`; the ledger prints `[formula = value]`, checks it against stock (`capacity`), and flags a stated `qty`
     that disagrees with it. Every limited stock (material, reagent or consumable count on hand) is a
     `capacity`. Put each version's own stated totals in the plan as `"claims": {"total_cost": <x>, "makespan": <h>,
     "labor": <h>}` (only figures the version states): the ledger prints them next to its own numbers, and every
     difference is a finding with its cause. Encode the days a version states for a booked step as `not_before`.
   - A step that must follow its predecessor without delay is its own step with `"max_delay": <h>`; work that can
     wait for a booking is a separate step (with the holding condition in between as a confirmation item). The ledger flags a time-critical step pushed late.
   - A resource's `lead_time_days` delays only the steps whose `uses` list it: attach a purchased item to the first
     step that consumes it, not to an earlier step that does not need it. A turnaround (external analysis) is the
     `wait` of the step that submits the samples.
   - `plans`: the candidate plans/settings the case gives (as written; a version that runs several levels lists them,
     e.g. `"params": {"speed": [200, 400]}`: every level is checked against its domain and every constraint), plus your recommended setting (`id` `REC`) with its per-run steps, so its cost/time is computed like the others. If the model gets long, put your own new plan in a second file
     `/app/work/model_final.json` = `{"plans": [...]}` (merged automatically) in a separate reply. Steps: `duration` and `wait` in the model's `time_unit`, `after` (dependencies), `uses`
     (resource + qty in that resource's unit, labor included; a quantity the plan does not state but you need for a
     complete bill gets `"assumed": true, "basis": "<why this number>"`: the ledger labels it and never lets an
     assumed quantity alone create a budget/capacity blocker), `labor`. Price every version on the same bill of
     materials; count each wait once. `params` = the plan's parameter values;
     `quantities` = counts the plan states (samples, replicates, runs).
   - `search`: the parameters to scan, the hard limits as `constraints` expressions, `objective`, and the response
     source: `response_table` (a CSV under /app/work/tables with one column per parameter + `response_column`, e.g. the
     case's historical runs; nearest measured point is used and labelled) or `response_expr` (only a relation the inputs
     state, e.g. a fitted model printed by the source, with its locator in `answer.response_metrics`); `cost_expr` per
     run from the contract prices, `cost_budget`. If neither a table nor a stated relation exists, omit the response:
     the grid still yields the feasible set and the space-filling design, and the answer says that the response is unknown.
     With a table, set `"response_model": "linear"` to rank by an OLS fit on the measured runs (coefficients, R2,
     residual SD and the worst-fitting rows are printed; points outside the measured range are labelled EXTRAPOLATED)
     and report the nearest measured value next to it. Before fitting, drop rows the inputs mark as invalid with
     `"exclude_rows": ["<expr over the table's columns>", ...]` (rows the inputs themselves call invalid,
     excluded or unreliable, by their own rule or flag); the ledger lists every excluded row and its
     rule and fits on the rest; the n you state must equal the fitted n. Give `"replicate_sd"` (run-to-run SD stated
     in the inputs) so the prediction half-width = 2 x sqrt(fit residual SD^2 + replicate SD^2). When the goal is a
     window, set `"target_band": [low, high]` (ranking by distance to the band) instead of maximise/minimise. Further targets (e.g. a second quality metric) go in
     `"extra_responses": [{"column": "<col>", "op": ">=", "value": <x>}]`; `"target": <x>` counts points reaching the
     main target. Points meeting every extra target are ranked first. `pred_95_halfwidth` (2 x residual SD) is the
     prediction uncertainty; an extrapolated point is a candidate to test, never a promised result. When several
     targets exist, recommend a point that meets ALL of them by the fit (or say none does), not the best on one.
   - After the first compute, add `"rounds": [{"id": "R1", "points": [{<param>: <value>, ...}, ...]}, ...]` with the
     exact points you propose per round, plus `"batch_key"` (the parameter one equipment load must share, e.g. a shared chamber
     pressure) and `"batch_capacity"` (points per load) when the inputs state them, and re-run step 4: every point
     is checked against the domains and limits, costed, predicted, and the loads per round are counted. Add
     `"duration_expr"` (per-run time formula; or `"duration_param"` when one parameter IS the run time), `"load_overhead"` (setup time per load), `"round_wait"` (e.g. a stated
     analysis turnaround before the next round can be chosen), `"time_budget"` and `"cost_budget_total"`
     from the inputs: the ledger then prints each round's time and the sequential campaign time against the budget.
     Controls, repeats and blanks you propose go into the rounds (as points, or `"extra_runs": [{"label", "cost"}]`)
     so they are counted. Quote round costs, loads and campaign time only from this output; replace any point it
     marks INFEASIBLE and shorten or overlap rounds if the campaign exceeds the time budget.

4. **Compute (1-3 calls):** `python3 /skills/weekly-skill/scripts/plan_calc.py --design 6`
   It prints per plan: total cost with every `qty x unit_price` line, makespan via the dependency chain incl. waits,
   lead times and booking start, capacity overruns, parameter-domain violations (with the nearest allowed value),
   constraint margins and a verdict (feasible / conditional / infeasible); with `search` also the feasible grid size, top points, the best point within budget, the cost-response Pareto front and a 6-point space-filling initial design over the feasible set. It writes
   `/app/output/plan_ledger.md` and `.csv`, and refreshes `/app/output/result.json` with a PROVISIONAL computed answer
   (so a usable result exists even if the run is cut short). If it reports an error, fix model.json with a small edit
   and re-run (max 2).
   Use these computed numbers everywhere; never re-derive totals by hand. When the case has calendar dates
   (approval meetings, delivery dates, a window end), turn the critical path into dates with
   `python3 /skills/weekly-skill/scripts/exp_dates.py chain <start> "<event>:+Nwd" "<event>:=YYYY-MM-DD" ... --end <date>`. If a computed result contradicts a plan's own
   stated estimate, that is a finding: report both numbers and the cause.
5. **Write the answer in two files (1 reply each).** Shape: `/skills/weekly-skill/templates/answer.template.json`
   (invented example values; keep its keys). `/app/work/answer_1.json` = `summary`, `status`, `parameters`, `response_metrics`, `recommendation`, `search_strategy`, `stopping_rule`.
   `/app/work/answer_2.json` = `tradeoffs`, `controls`, `risks`, `confirmations`, `basis`, `assumptions`, `uncertainty`, `missing_information`, `change_log`, `contract`.
   Every list item carries `source` (input locator such as `draft_B.md L<n>`, `rates.csv L<n>` (file line, header =
   L1), `book.xlsx sheet!R<n>`, `paper.pdf p<n>`,
   `terms.json:$.<list>[<i>]`, or `plan_ledger.md` / `derived: <formula>` for computed values). Add `quote`
   (5-25 words copied exactly) only where a statement rests on a sentence of the source; the finalizer checks it.
   `contract` maps each output_contract field of the case to the section name(s) that answer it (e.g.
   `{"basis_and_risks": ["basis", "risks"]}`), or to a short text for a field no section covers.
   Run `exp_finalize.py --profile optimize` once right after answer_1.json (it already yields a valid result.json),
   then write answer_2.json.
6. **Finalize (1 call):** `python3 /skills/weekly-skill/scripts/exp_finalize.py --profile optimize`
   It writes `/app/output/result.json` (case_id + every output_contract field + all sections + `execution_table`
   (day-by-day steps of the recommended plan with their cost lines, from the ledger) + the computed ledger/profile +
   a verification record), `report.md` (`report.html` with pandoc), and prints ERROR/WARN lines.
7. **Fix and re-run (max 2 rounds).** Fix each ERROR and the source/quote/contract WARNs with small edits to the
   answer files, then run step 6 again. Stop after 2 rounds; remaining issues stay listed in `verification`.
   Make the **last** run `exp_finalize.py --profile optimize --render` (adds report.pdf + a PNG preview, ~20 s).
   End with a 3-line summary.

## What a good recommendation contains (check before writing)

- `parameters`: every key parameter with unit, finite domain, hard limits (equipment range, material limit, safety
  threshold, each with source), and interactions (e.g. a limit on one parameter that depends on another).
- `response_metrics`: definition, unit, measurement method, acceptable variation (replicate SD from the inputs when
  available), and how it is predicted (historical table, stated relation, or unknown) with its uncertainty.
- `recommendation`: value + allowed interval + unit + basis for each parameter, inside the feasible grid, with the
  predicted response (basis and uncertainty) and the cost/time per run from the ledger; never a value outside its
  domain or limit. If the target cannot be reached inside the limits, say so and give the closest feasible point.
- Every proposed value (recommendation, intervals, round points) is a member of the finite domain AND inside the
  limits: an interval is the list of allowed domain values around the recommendation, not a continuous range.
- `search_strategy`: round 1 = feasible points spread over the promising region (start from the plan_calc design,
  drop regions the history already rules out), rounds 2+ = how new points are chosen
  from results (e.g. local refinement around the best feasible point, one-factor steps along the domain grid), points
  per round, cost/time per round from the ledger, total within budget.
- The recommended interval per parameter lists only domain values at which every constraint holds AND the predicted
  response meets every target; state every limit in the form the inputs give it.
- Per-run time comes from the relations the inputs give: set
  `"duration_expr": "<formula over the parameters>"` in `search` so every round point
  gets its own run time; `batch_key`/`batch_capacity` only when one equipment load really holds several points.
  `cost_expr` contains every per-run item of the REC plan's ledger (equipment, material by its formula, analysis,
  labor), so a round's cost equals points x the REC per-run cost. The campaign
  is costed in the ledger with every point, replicate, control and blank (`rounds` + `extra_runs`): quote only
  ledger totals and check them against every capacity, stock and staff limit the inputs state.
- A verdict per candidate version (in `tradeoffs` or as a per-version verdict list): feasible / conditional / rejected, the
  violated constraint or wrong expectation with its arithmetic, and the corrected expectation.
- `stopping_rule`: explicit (target met in n replicate runs; no improvement > x for two rounds; budget or run cap).
- `tradeoffs`: cost vs response (Pareto points), what is given up for a cheaper or faster option.
- Data quality: flag historical runs that look inconsistent (e.g. far from neighbours) and say whether they were used.
- Source relations beat the fit: a qualitative statement in the source is encoded as a search `constraint` (or the region is marked untested) before
  ranking; never recommend a point the source says behaves differently just because a linear fit extrapolates well.

## Rules

- Every number comes from an input (with locator) or from the calculator (ledger). Never invent prices, specs, model
  numbers, measured values, approvals or dates. An acceptance threshold or stop-loss value cites the source value for
  the SAME material and condition; a threshold you derive shows its formula and result (`derived: <formula> = <x>`).
  Never borrow a value measured on another condition as a benchmark.
- Every count you state (units, replicates, blanks, samples, hours, days) equals the ledger's; recheck them against
  `plan_ledger.md` before finalizing. Measurement overhead (standards, blanks, check samples, re-runs, labor for setup)
  is counted. Write plain, precise technical English. Missing input = a named item in `missing_information` plus a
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
