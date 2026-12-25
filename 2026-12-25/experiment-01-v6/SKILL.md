---
name: experiment-plan-generator
description: "Required for every 实验方案生成与优化 case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. 实验方案生成与优化 / experiment plan generation and revision: executable plan from goal, source, resource/price/booking contract, parameter domains and candidate versions: hypotheses, variables, controls, computed cost/time ledger, risks, confirmations."
---

# 实验方案生成与优化 (experiment plan generation and revision), experiment-plan-generator 6.0.0

**Start here.** Read this whole file before any other tool call on the case, then follow the steps in order with the
bundled scripts; do not hand-build the deliverables or write your own generator scripts.

What this adds over a plain answer: Turns a research goal, its scientific source, the organizer resource/price/booking contract, finite parameter domains and versioned candidate plans into one executable, schedulable plan: testable hypotheses, operationally defined variables, controls matched to confounders, steps bound to equipment and parameters inside their domains, a computed cost/time ledger (`plan_calc.py` with exclusive-resource scheduling, failure-chain retry impact, bill-of-materials parity, missing-price lower-bound checks, and multi-version arithmetic diff / Pareto comparison), exact noncentral-t power and sample-size calculations (`plan_stats.py`), readouts with acceptance criteria, risks with stop-loss and fallbacks, and confirmation items. Every item carries an input locator; the finalizer checks sources, verbatim quotes, six-dimension completeness, failure-chain coverage, and the contract fields, and writes a verification record.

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
3. **Write `/app/work/model.json` (1-3 replies).** Shape: `/skills/weekly-skill/templates/model.template.json`
   (its values are invented placeholders). `plan_calc.py` merges every `/app/work/model_*.json` into `model.json` automatically; on large cases (3+ detailed candidate versions), split into short replies to stay well below the token cap: `model.json` (resources/parameters/constraints), `model_candidates.json` (`V1`, `V2`, `V3`), and `model_final.json` (`FINAL`, written AFTER the first `plan_calc.py` run). Encode only what the inputs state, each with its `source` locator:
   - `resources`: every instrument, consumable, service and labor rate of the contract: `unit`, `unit_price`, `status`
     (`available`, `bookable`, `purchase`, `outsource`, `unavailable`), `capacity` (bookable hours or stock),
     optional `max_per_day`, `earliest_start_day` / `lead_time_days` (days from plan start). A missing price stays out
     (`unit_price` omitted) and goes to `missing_information`, never estimated silently: `plan_calc.py` marks the plan
     `cost_basis: lower_bound_incomplete` and flags low budget headroom (<10%) as a condition.
     For exclusive physical/compute resources with discrete availability, set `exclusive: true`, `windows` (list of
     `[start, end]` pairs in the model's `time_unit` from a documented origin), and optional `units` (pool size when
     identical units are interchangeable); add `hold_during_wait: true` on a `uses` item only when a step keeps the
     instrument occupied during its `wait`.
   - `parameters`: every finite domain (`values` list, or `min`/`max`/`step`) with unit and source.
   - `constraints`: budget, deadline (same time unit as the steps), capacities, material/safety limits as `expr`
     (e.g. `"temp_C <= 70"`), each with source; `hard: false` only for preferences. Required design elements (a
     control the case or source demands, a minimum number of independent replicates) also go here as `expr` on plan
     `quantities` (e.g. `"n_negative_control_runs >= 1"`, `"n_independent_batches >= 3"`): a plan that does not state
     the quantity fails the requirement, so the ledger verdict reflects missing controls too.
   - A resource's `lead_time_days` delays only the steps whose `uses` list it: attach a purchased item to the first
     step that consumes it, not to an earlier step that does not need it. A turnaround (external analysis) is the
     `wait` of the step that submits the samples.
   - `plans`: one entry per candidate version exactly as written (e.g. v1, v2, v3; ids `V1`, `V2`, `V3`). Your revised
     final plan (`id` `FINAL`, version `final`, fixing every problem the ledger and the source show) goes in a separate
     reply AFTER the first `plan_calc.py` run, as `/app/work/model_final.json` = `{"plans": [FINAL]}`; then re-run
     `plan_calc.py`. Encode every quantity each version states (instrument hours, sample counts, operator hours given as
     a total go in as a labor `uses` line); where a version is silent, encode nothing and record the gap. In FINAL, set
     `not_before` (hours/days from start) on steps that need a booking window or a delivered item, and optional
     `retry_duration` when a single retry takes a different time from `duration + wait`. Steps: `duration` and `wait` in
     the model's `time_unit`, `after` (dependencies), `uses` (resource + qty in that resource's unit, labor included; a
     quantity the plan does not state but you need for a complete bill gets `"assumed": true, "basis": "<why this number>"`:
     the ledger labels it and never lets an assumed quantity alone create a budget/capacity blocker), `labor`. Price
     every version on the same bill of materials (the ledger reports `bill_parity_warnings` when a priced resource is
     omitted); count each wait once. `params` = the plan's parameter values; `quantities` = counts the plan states
     (samples, replicates, runs).

4. **Compute (1-3 calls):** `python3 /skills/weekly-skill/scripts/plan_calc.py`
   It prints per plan: total cost with every `qty x unit_price` line (marking `lower_bound_incomplete` if any price is
   missing and flagging `<10%` headroom), makespan via minimum-makespan joint booking (`bookings.py`) when
   `exclusive`/`windows`/`units` exist or via the dependency chain incl. waits, lead times and booking starts,
   per-day capacity checks (`max_per_day`), **failure-chain analysis** (downstream-blocked steps and 1x retry impact
   vs the hard deadline), parameter-domain violations (with the nearest allowed value), constraint margins, relaxation
   hints, **multi-version `plan_diff`** (exact cost/makespan/labor/parameter deltas vs FINAL and cost-time Pareto
   status), and a verdict (feasible / conditional / infeasible). It writes `/app/output/plan_ledger.md` and `.csv`,
   and refreshes `/app/output/result.json` with a PROVISIONAL computed answer (so a usable result exists even if the
   run is cut short). If it reports an error, fix model.json with a small edit and re-run (max 2).
   When sample size, statistical power or MDE matters (or unit conversion is needed), run the exact stdlib
   noncentral-t calculator:
   `python3 /skills/weekly-skill/scripts/plan_stats.py paired --delta <d> --sd-diff <s> --n <n> --alpha 0.05`
   (subcommands: `two-sample`, `paired`, `anova`, `table`, `convert`).
   Use these computed numbers everywhere; never re-derive totals, power, or retry slack by hand. When the case has
   calendar dates (approval meetings, delivery dates, a window end), turn the critical path into dates with
   `python3 /skills/weekly-skill/scripts/exp_dates.py chain <start> "<event>:+Nwd" "<event>:=YYYY-MM-DD" ... --end <date>`.
   If a computed result contradicts a plan's own stated estimate, that is a finding: report both numbers and the cause.
5. **Write the answer in two files (1 reply each).** Shape: `/skills/weekly-skill/templates/answer.template.json`
   (invented example values; keep its keys). `/app/work/answer_1.json` = `summary`, `status`, `hypotheses`, `variables`, `controls`, `steps`, `parameters`, `resources`, `readouts`, `schedule` (day-indexed from `plan_ledger.md`), `statistics_power` (when computed with `plan_stats.py`), `time_cost` (pointing to the FINAL ledger numbers).
   `/app/work/answer_2.json` = `revision` (per candidate version V1/V2/V3: each defect with verbatim quote/evidence, exact arithmetic delta from `plan_diff`, and how FINAL fixes it), `basis`, `risks` (incl. `failure_mode`, `detection_criterion`, `consequence`, `mitigation`, `stop_loss`, `fallback`, tied to `failure_chain` blocked steps and retry slack), `confirmations` (with `owner_role` and `blocking` boolean), `assumptions`, `uncertainty`, `missing_information`, `change_log`, `contract`.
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
- Risks: failure mode, detection criterion, consequence (incl. downstream blocked steps and whether a 1x retry fits the deadline from `plan_ledger.md`'s failure-chain table), mitigation, stop-loss point, fallback path.
- Revision: for every candidate version (e.g. V1, V2, V3), each defect (domain violation, budget/time overrun, missing control, missing replicate, unbooked equipment, unsupported parameter) with exact arithmetic delta vs FINAL (`plan_diff` + cost-time Pareto tradeoff) and evidence, and how FINAL fixes it; keep what was right.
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
  extracts), `scripts/plan_calc.py` (cost/time/domain/constraint ledger, failure-chain retry impact, bill parity,
  missing-price lower-bound headroom, multi-version `plan_diff` & Pareto, comparison, grid search), `scripts/bookings.py`
  (minimum-makespan exclusive/windowed/multi-unit scheduler with critical-path recovery & conflict diagnostics),
  `scripts/plan_stats.py` (exact stdlib noncentral-t power, sample size, MDE, unit conversion), `scripts/exp_dates.py`
  (dated milestone chains, working/calendar days), `scripts/exp_finalize.py` (merge, verification, six-dimension &
  failure-chain audit, report), `scripts/exp_lib.py` (loaders: PyMuPDF or poppler `pdftotext` or OCR; openpyxl or a
  stdlib xlsx reader; scipy for .mat when present).
- `templates/` answer and model shapes (invented values). `README.md`: standalone usage, input/output, method,
  limits, failure handling, maintenance. `examples/` a minimal invented example, labelled as an example.
