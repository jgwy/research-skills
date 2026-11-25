---
name: experiment-feasibility-review
description: "Required for every 实验方案可行性评估 case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. 实验方案可行性评估 / experiment plan feasibility review: per-version seven-category checklist with plan and evidence locators, resource states, computed time/cost ledger, verdicts with named conditions."
---

# 实验方案可行性评估 (experiment plan feasibility review), experiment-feasibility-review 1.0.0

**Start here.** Read this whole file before any other tool call on the case, then follow the steps in order with the
bundled scripts; do not hand-build the deliverables or write your own generator scripts.

What this adds over a plain answer: Reviews each version of a proposed experiment plan against the inventory, booking calendar, prices, samples and ethics/safety rules: a seven-category checklist where every check cites the plan section and the evidence row, resource states (available / outsource / purchase / unavailable), a computed time and cost ledger (plan_calc.py), and a per-version verdict (feasible / conditionally feasible with named conditions / not feasible) that never treats "not written" as "satisfied". Every item carries an input locator; the finalizer checks sources,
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
     `earliest_start_day` / `lead_time_days` (days from plan start). A missing price stays out (`unit_price` omitted)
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
   - `plans`: one entry per version under review, exactly as written (ids `V1`, `V2`, `V3`). Where a version is silent on a quantity, encode nothing for it and record the gap; do not repair the plan here. If the model gets long, put your own new plan in a second file
     `/app/work/model_final.json` = `{"plans": [...]}` (merged automatically) in a separate reply. Steps: `duration` and `wait` in the model's `time_unit`, `after` (dependencies), `uses`
     (resource + qty in that resource's unit, labor included; a quantity the plan does not state but you need for a
     complete bill gets `"assumed": true, "basis": "<why this number>"`: the ledger labels it and never lets an
     assumed quantity alone create a budget/capacity blocker), `labor`. Price every version on the same bill of
     materials; count each wait once. `params` = the plan's parameter values;
     `quantities` = counts the plan states (samples, replicates, runs).

4. **Compute (1-3 calls):** `python3 /skills/weekly-skill/scripts/plan_calc.py`
   It prints per plan: total cost with every `qty x unit_price` line, makespan via the dependency chain incl. waits,
   lead times and booking start, capacity overruns, parameter-domain violations (with the nearest allowed value),
   constraint margins and a verdict (feasible / conditional / infeasible). It writes
   `/app/output/plan_ledger.md` and `.csv`, and refreshes `/app/output/result.json` with a PROVISIONAL computed answer
   (so a usable result exists even if the run is cut short). If it reports an error, fix model.json with a small edit
   and re-run (max 2).
   Use these computed numbers everywhere; never re-derive totals by hand. When the case has calendar dates
   (approval meetings, delivery dates, a window end), turn the critical path into dates with
   `python3 /skills/weekly-skill/scripts/exp_dates.py chain <start> "<event>:+Nwd" "<event>:=YYYY-MM-DD" ... --end <date>`. If a computed result contradicts a plan's own
   stated estimate, that is a finding: report both numbers and the cause.
5. **Write the answer in two files (1 reply each).** Shape: `/skills/weekly-skill/templates/answer.template.json`
   (invented example values; keep its keys). `/app/work/answer_1.json` = `summary`, `status`, `checklist` (all versions), `verdict` (one entry per version).
   `/app/work/answer_2.json` = `conditions`, `time_estimate`, `sample_check`, `risks`, `confirmations`, `missing_information`, `assumptions`, `uncertainty`, `change_log`, `contract`.
   Every list item carries `source` (input locator such as `draft_B.md L<n>`, `rates.csv L<n>` (file line, header =
   L1), `book.xlsx sheet!R<n>`, `paper.pdf p<n>`,
   `terms.json:$.<list>[<i>]`, or `plan_ledger.md` / `derived: <formula>` for computed values). Add `quote`
   (5-25 words copied exactly) only where a statement rests on a sentence of the source; the finalizer checks it.
   `contract` maps each output_contract field of the case to the section name(s) that answer it (e.g.
   `{"basis_and_risks": ["basis", "risks"]}`), or to a short text for a field no section covers.
   Run `exp_finalize.py --profile feasibility` once right after answer_1.json (it already yields a valid result.json),
   then write answer_2.json.
6. **Finalize (1 call):** `python3 /skills/weekly-skill/scripts/exp_finalize.py --profile feasibility`
   It writes `/app/output/result.json` (case_id + every output_contract field + all sections + the computed
   ledger/profile + a verification record), `report.md` (`report.html` with pandoc), and prints ERROR/WARN lines.
7. **Fix and re-run (max 2 rounds).** Fix each ERROR and the source/quote/contract WARNs with small edits to the
   answer files, then run step 6 again. Stop after 2 rounds; remaining issues stay listed in `verification`.
   Make the **last** run `exp_finalize.py --profile feasibility --render` (adds report.pdf + a PNG preview, ~20 s).
   End with a 3-line summary.

## What a good review contains (check before writing)

- `checklist`: one row per check per version, covering all seven categories: `hypothesis_variables`, `controls`,
  `equipment_materials`, `time_cost`, `parameter_range`, `risk_exception`, `ethics_safety` (plus `samples`). Each row:
  `id`, `version`, `category`, `plan_locator` (file + section/line), `requirement` (what the plan needs),
  `evidence` (inventory/calendar/price/rule row), `resource_state` for resources (`available`, `outsource`,
  `purchase`, `unavailable`), `verdict` (`pass`, `fail`, `conditional`, `not_stated`, `cannot_determine`),
  `condition` (what must happen for pass), `action` (fix, owner, by when).
- `verdict` per version: `feasible`, `conditionally_feasible` or `not_feasible`. First classify every failing item:
  `protocol_edit` (add a control, a step, replicates), `purchase` (with its arrival date), `booking`, `substitute`
  (listed alternative) -> a CONDITION with cost/date; only an item no action inside the window can fix is a blocker,
  written as `{"item", "why_unresolvable", "source"}`. A version whose failures are all conditions is
  `conditionally_feasible`. A delta version inherits its parent's blockers: list them again. Earliest start/finish
  as dates from the exp_dates chain (purchases ordered on day 1 unless the inputs say otherwise).
- `time_estimate`: per version a DATED milestone chain (order/approval/delivery dates, preparation and waiting
  times, runs) computed with `python3 /skills/weekly-skill/scripts/exp_dates.py chain <start> "<event>:=<date>"
  "<event>:+<N>wd" "<event>:+<N>d" ... --end <window end>` (working vs calendar days explicit), compared with the window
  end date; device and hands-on hours from the ledger are a separate occupancy check against booking capacity. Never
  compare summed hours with a window measured in working days.
- Rules file: every rule becomes at least one check; each rule that the inputs do not show as fulfilled (approval,
  document, training, record) is also a confirmation item with owner role and the document needed.
- `sample_check`: source, quantity, storage, consent/approval status vs when the plan needs the samples.
- Ethics/safety: human or animal material, hazardous reagents, personal data: which approval level, which documents,
  how long (from the rules provided; otherwise a confirmation item).
- Never count an unwritten item as satisfied; never close a review with only "needs further confirmation": name the
  check, the person/role and the condition.
- Coverage: one check per material, reagent, cell/sample, instrument and procedure step that each version names
  (look each up in the inventory/price list: absent = `not_stated`/`purchase`, never assumed in stock), plus checks
  for validity dates, records and completeness of each procedure.
- Version deltas: for each version, what changed vs the previous one and what the change breaks. A version
  written as "changes vs vN" inherits everything else from vN: never claim it drops something it does not mention.
- Breadth: aim for 12-20 checks per version; every version gets the seven categories, including missing controls,
  replicate independence (technical vs independent replicates), facility status and stock of every consumable.
- A blocker must rest on stated quantities; if it depends on a number you assumed, it is a condition with the
  assumption named (the ledger separates `stated_cost` from assumed lines).
- Derive durations and quantities from the protocol text: exposure/incubation/turnaround times enter the ledger
  as `duration`/`wait`; consumables from counts (units per run x runs x replicates -> pack size -> packs, rounded up),
  written out in the ledger `quantities` or in `time_estimate.formula`; a quantity that depends on an unstated
  layout is given as a range with the assumption.
- Blocking vs conditional: blocking = cannot be met inside the window by any action the inputs allow (approval date
  after the deadline, item unavailable with no listed substitute, budget exceeded on unavoidable items). Anything
  an edit, purchase, rescheduling or substitution the inputs allow can settle inside the window is a CONDITION with its
  cost/date, not a blocker. A version is `not_feasible` only because of real blockers; list the conditions anyway. Keep labor and quantities consistent across versions unless a stated change
  explains the difference.
- Fix every finalizer WARN about numbers before you finish. One source of truth: each date, verdict and count is
  stated once (in its section) and every other mention repeats that value; when the ledger's mechanical check and your
  reviewed verdict differ, fix the model or explain it in the verdict's `ledger_disagreement`.
- Compare capacity with the load present at the same time, not with the total over the protocol.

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
  extracts), `scripts/plan_calc.py` (cost/time/domain/constraint ledger, comparison, grid search), `scripts/exp_dates.py` (dated milestone chains, working/calendar days; plan tasks), `scripts/exp_finalize.py` (merge, verification, report), `scripts/exp_lib.py` (loaders: PyMuPDF
  or poppler `pdftotext` or OCR; openpyxl or a stdlib xlsx reader; scipy for .mat when present).
- `templates/` answer and model shapes (invented values). `README.md`: standalone usage, input/output, method,
  limits, failure handling, maintenance. `examples/` a minimal invented example, labelled as an example.
