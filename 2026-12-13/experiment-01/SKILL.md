---
name: experiment-plan-generator
description: "Required for every 实验方案生成与优化 case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. 实验方案生成与优化 / experiment plan generation and revision: executable plan from goal, source, resource/price/booking contract, parameter domains and candidate versions: hypotheses, variables, controls, computed cost/time ledger, risks, confirmations."
---

# 实验方案生成与优化 (experiment plan generation and revision), experiment-plan-generator 1.1.0

**Start here.** Read this whole file before any other tool call on the case, then follow the steps in order with the
bundled scripts; do not hand-build the deliverables or write your own generator scripts.

What this adds over a plain answer: Turns a research goal, its scientific source, the organizer resource/price/booking contract, finite parameter domains and versioned candidate plans into one executable, schedulable plan: testable hypotheses, operationally defined variables, controls matched to confounders, steps bound to equipment and parameters inside their domains, a computed cost/time ledger (plan_calc.py), readouts with acceptance criteria, risks with stop-loss and fallbacks, and confirmation items. Every item carries an input locator; the finalizer checks sources,
verbatim quotes and the contract fields, and writes a verification record.

## Booking an actual physical instrument

This workflow covers materials characterization, physical metrology and numerical experiments. Distinguish a resource's total purchased quantity from the periods when the instrument and its operator can actually work. For a single exclusive instrument or operator set `exclusive: true` and provide `windows` as pairs of start and end offsets in the model's common `time_unit` from a documented origin. Overlapping windows describe one instrument and are merged. A resource without explicit windows is continuous only when that assumption is justified. Use a separate identifier for each independently available unit.

A step's `uses` line supplies a billable quantity. All its exclusive resources must be available simultaneously throughout `duration`. A separate `wait` delays dependents but releases the instrument, unless the corresponding use has `hold_during_wait: true`. Split a partly staffed step into separately sourced phases. Respect `after`, `not_before`, optional `finish_by` and the final deadline. The solver tries dependency-compatible orderings. Report the actual schedule and occupancy in the ledger; a lower bound alone does not establish an executable run. If the bounded search stops early, label the calendar unresolved. Reviews and confirmation fields supplied by the user remain distinct from the finalizer's internal check record.

## Hard limits of this run

- 64 model requests, 900 s, 16,384 tokens per reply **including hidden thinking**. A reply that reaches the cap
  ENDS THE RUN at once (no result beyond what is already on disk). Measured cause: thinking through the whole design,
  or the whole model, inside one reply. So: **one small decision per reply.** Each reply writes one file of at most
  ~120 lines. Do not plan the final design while you transcribe inputs; do not re-check every number in your head
  (the calculator does that). If you are unsure, write your current best version now and refine it after plan_calc.
- Long tool output is cut and bash calls are time-limited; keep both short.
- Do not use subagents. Use only the /input materials; do not call web search or external APIs unless the case explicitly
  provides an endpoint. Do not read the scripts' source or README.md.
- Target: 18-30 requests and under 600 s. A contract-complete draft `result.json` exists from step 1 on; plan_calc
  replaces it with a computed provisional answer; every later step improves it. Run `date -u` in your first command
  and before step 5; if more than 9 minutes have passed, write compact answer files and finalize at once.

SKILL_DIR = `/skills/weekly-skill` (read-only). Work in `/app/work`; deliverables go to `/app/output`.

## Steps

1. **Prepare (1 call).**
   `python3 /skills/weekly-skill/scripts/exp_prepare.py --input /input --work /app/work --out /app/output`
   It finds case.json, prints the output_contract fields, the instruction and every file (PDF/DOCX/XLSX/CSV/JSON/MD/MAT)
   with a preview, extracts each to `/app/work/extract/<file>.txt` with locators (`=== pN ===` pages, `L<n>` lines,
   `<sheet>!R<n>` rows) and tables to `/app/work/tables/*.csv`, and writes a draft `/app/output/result.json`.
   If the summary was cut: `cat /app/work/inventory.md`. A WARN line names files that were listed but not extracted: read
   those you need from /input yourself.
2. **Read the materials (1-4 calls).** `cat` all short extracts in one call (`cat /app/work/extract/<a>.txt /app/work/extract/<b>.txt ...`) for every short file
   (plans, contracts, price lists, domains, rules, notes). For a long paper use
   `python3 /skills/weekly-skill/scripts/exp_find.py "keyword|other" --file <name>` and
   `python3 /skills/weekly-skill/scripts/exp_find.py --page <name> 3`, and read the methods/results parts that the case
   depends on. Read the actual files; never assume content from a file name or label. Note the locator of every number
   you will use (file + page/line/row/JSON path).
3. **Encode the inputs in three short files, one reply each (transcription first, design last).**
   Shape of all three: `/skills/weekly-skill/templates/model.template.json` (invented placeholder values).
   plan_calc merges every `/app/work/model_*.json` into `model.json` automatically.
   - **3a `/app/work/model.json` = resources, parameters, constraints only (no plans, no design decisions).**
     Write it in the reply right after reading. In this reply do NOT work out the final design, its step list, its
     labor sum or its day schedule: those come later, one per reply (3c, then step 5), with the ledger's numbers in
     front of you. Measured failure: a reply that tried to lay out the whole final schedule while still transcribing
     inputs reached the token cap and ended the run with no plan.
     - `resources`: every instrument, consumable, service and labor rate of the contract: `unit`, `unit_price`,
       `status` (`available`, `bookable`, `purchase`, `outsource`, `unavailable`), `capacity` (bookable hours or
       stock), `earliest_start_day` / `lead_time_days` (days from plan start). A missing price stays out (`unit_price`
       omitted) and goes to `missing_information`, never estimated silently.
     - `parameters`: every finite domain (`values` list, or `min`/`max`/`step`) with unit and source.
     - `constraints`: budget, deadline (same time unit as the steps), capacities, material/safety limits as `expr`
       (e.g. `"temp_C <= 70"`), each with source; `hard: false` only for preferences. Required design elements (a
       control the case or source demands, a minimum number of independent replicates) also go here as `expr` on plan
       `quantities` (e.g. `"n_negative_control_runs >= 1"`, `"n_independent_batches >= 3"`): a plan that does not
       state the quantity fails the requirement, so the ledger verdict reflects missing controls too.
   - **3b `/app/work/model_candidates.json` = `{"plans": [V1, V2, V3]}`**: each candidate version exactly as written
     (ids `V1`.., `version` as labelled). Encode every quantity each version states (instrument hours, sample counts,
     operator hours given as a total go in as a labor `uses` line); where a version is silent, encode nothing and
     record the gap. Then run step 4 once: the ledger lists each candidate's cost, time, domain and capacity problems.
   - **3c `/app/work/model_final.json` = `{"plans": [FINAL]}`** (`id` `FINAL`, version `final`), written after the
     first ledger: start from the candidate with the fewest problems, fix each problem the ledger and the source show
     (nearest allowed value, missing control as real runs, fewer conditions to fit budget/hours/windows), keep what was
     right. Set `not_before` on steps that need a booking window or a delivered item so the day schedule is executable.
     Check FINAL against these four points before writing it (they are the most common review losses):
     (1) the comparator arm gets every processing step the test arm gets except the factor tested (same heat
     treatment, solvent, storage, session), as real costed runs; (2) every control the source or case demands is a
     run with a count; (3) replicates are independent units (batches, specimens), not repeated readings;
     (4) instrument-limited runs are spread over the booking windows and per-day capacity, not stacked on one day.
     Then run step 4 again; if FINAL is still infeasible, edit model_final.json (small edit) and re-run (max 2).
   - Plan fields: steps with `duration` and `wait` in the model's `time_unit`, `after` (dependencies), `uses`
     (resource + qty in that resource's unit, labor included; a quantity the plan does not state but you need for a
     complete bill gets `"assumed": true, "basis": "<why this number>"`), `labor`. A purchased item's lead time delays
     only the steps whose `uses` list it: attach it to the first step that consumes it. A turnaround (external
     analysis) is the `wait` of the step that submits the samples. Price every version on the same bill of materials;
     count each wait once. `params` = the plan's parameter values; `quantities` = counts the plan states.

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
   (invented example values; keep its keys). `/app/work/answer_1.json` = `summary`, `status`, `hypotheses`, `variables`, `controls`, `steps`, `parameters`, `resources`, `readouts`, `schedule`, `time_cost` (pointing to the FINAL ledger numbers).
   `schedule` (written only now, from the FINAL ledger) = the executable day-by-day table of FINAL, one row per day used: `day` (and weekday/date when the
   case gives a calendar), `actions` (which runs/batches/samples), `instrument_hours` (per instrument, inside its
   booking window and per-day limit), `labor_h`, `waiting_for` (deliveries, turnarounds). Respect lead times
   (order day + lead time = first use day), booking windows, weekends/working days and per-day capacity; keep timed
   pairs (e.g. a conditioning step and the measurement it prepares) together per run. The ledger's hour offsets are a check, not
   the schedule.
   `/app/work/answer_2.json` = `revision` (per candidate version: each defect with evidence and how FINAL fixes it), `basis`, `risks`, `confirmations`, `assumptions`, `uncertainty`, `missing_information`, `change_log`, `contract`.
   Every list item carries `source` (input locator such as `draft_B.md L<n>`, `rates.csv L<n>` (file line, header =
   L1), `book.xlsx sheet!R<n>`, `paper.pdf p<n>`,
   `terms.json:$.<list>[<i>]`, or `plan_ledger.md` / `derived: <formula>` for computed values). Add `quote`
   (5-25 words copied exactly) only where a statement rests on a sentence of the source; the finalizer checks it.
   `contract` maps each output_contract field of the case to the section name(s) that answer it (e.g.
   `{"basis_and_risks": ["basis", "risks"]}`), or to a short text for a field no section covers.
   Run `exp_finalize.py --profile generate` once right after answer_1.json (it already yields a valid result.json),
   then write answer_2.json.
6. **Finalize (1 call):** `python3 /skills/weekly-skill/scripts/exp_finalize.py --profile generate`
   It writes `/app/output/result.json` (case_id + every output_contract field + all sections + the computed
   ledger/profile + a verification record), `report.md` (`report.html` with pandoc), and prints ERROR/WARN lines.
7. **Fix and re-run (max 2 rounds).** Fix each ERROR and the source/quote/contract WARNs with small edits to the
   answer files, then run step 6 again. Stop after 2 rounds; remaining issues stay listed in `verification`.
   Make the **last** run `exp_finalize.py --profile generate --render` (adds report.pdf + a PNG preview, ~20 s).
   End with a 3-line summary.

## What a good plan contains (check before writing)

- Hypotheses: each testable, with direction, the statistic and the decision rule (e.g. "R_treated / R_control >= 1.5,
  three independent batches, two-sided t-test alpha 0.05"), from the source's own metric.
- Variables: independent, dependent, controlled and confounders; each with operational definition, measurement method,
  unit and levels inside the finite domain.
- Controls: derive them from the confounders: blank / negative / positive / vehicle / process control /
  dose gradient; for each say what it rules out. One control is rarely enough.
  List every processing difference between the test arm and its comparator (storage, solvent, handling,
  instrument session); each difference other than the factor tested needs a matching control or a confirmation item.
  Controls that a hypothesis or risk relies on must appear as real runs in `steps` with their count.
- Statistics consistent with the design: replicates are independent units (batches), not repeated readings; the
  test matches the design's blocking and pairing.
- Steps: bound to the contract's equipment and consumables, with parameters, durations, dependencies and what runs in
  parallel; booking windows and lead times respected (the ledger checks them).
- Readouts and acceptance criteria per step (what counts as success, what triggers a repeat).
- Risks: failure mode, detection criterion, consequence, mitigation, stop-loss point, fallback path.
- Revision: for every candidate version, each defect (domain violation, budget/time overrun, missing control,
  missing replicate, unbooked equipment, unsupported parameter) with evidence, and how FINAL fixes it; keep what was right.
  Each revision item carries `quote` = the exact words of that version the defect rests on (or "silent" when the
  version does not mention the point); the finalizer checks the quote. A value inside its finite domain is not a
  domain violation; if the source does not support it, say exactly that.
- Do not add `criteria` (weighted comparison) in this task unless the case asks for a ranking: FINAL is judged by
  the ledger verdict and the requirements, not by a score against the candidates.
- If no plan can satisfy every hard constraint, say which constraint binds and give the closest plan plus the change
  (more budget, fewer conditions, another instrument) that would make it feasible.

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
