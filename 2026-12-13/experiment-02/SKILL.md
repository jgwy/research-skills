---
name: experiment-feasibility-review
description: "Required for every 实验方案可行性评估 case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts. Experiment plan feasibility review: per-version seven-category checklist (hypothesis/variables, controls, equipment/materials, time/cost, parameter range, risk/exception, ethics/safety) with plan and evidence locators, resource states, a show-your-work arithmetic sheet for dates/capacity/cost, verdicts with named conditions or blockers, and an executable recommended plan."
---

# 实验方案可行性评估 / experiment plan feasibility review (experiment-feasibility-review 2.0.0)

**Start here.** Follow the steps in order. The scripts do extraction, arithmetic and assembly; you do the judging.

What this adds over a plain answer: every judgement is a check row tied to a plan line and an evidence row (contract,
stock, rule, source page); every date, capacity and cost number comes from a written formula in an arithmetic sheet
(`calc.py`) instead of a guess; verdicts separate fixable conditions (what, who, by when) from real blockers (why no
allowed action fixes them); "not written in the plan" is never "satisfied"; the finalizer checks sources, quotes and
the output contract and writes a verification record.

## Hard limits of this run

- 64 model requests, 900 s, 16,384 tokens per reply **including reasoning**. A reply that reaches the cap is lost.
  **Think briefly and write**: do not draft the whole review in your reasoning; decide row by row while writing the
  file. Keep each reply under ~6,000 tokens; one work file per reply.
- Target: 16-24 requests, under 600 s; model replies are slow (a long reply can take 2-3 minutes). Run `date -u` in
  the first command and before steps 4 and 5; if more than 8 minutes have passed at step 4 or 11 minutes at step 5,
  write compact files (essential rows only) and finalize at once. A partial result that names its limits beats none.
- Use only /input; no web search, no subagents. Do not read the scripts' source; `--help` is enough.

SKILL_DIR = `/skills/weekly-skill` (read-only). Work in `/app/work`; deliverables in `/app/output`.

## Steps

1. **Prepare (1 call).** `date -u; python3 /skills/weekly-skill/scripts/exp_prepare.py --input /input --work /app/work --out /app/output`
   Prints the output_contract fields, the instruction and every file with a preview; writes extracts with locators
   (`L<n>` lines with header = L1, `=== pN ===` pages, `<sheet>!R<n>` rows, JSON lines) to `/app/work/extract/` and a
   contract-complete draft `/app/output/result.json`.
2. **Read everything (1-3 calls).** In ONE call print all short extracts:
   `cd /app/work/extract && for f in *; do echo "=== $f"; cat "$f"; done | head -c 60000`.
   For a long source document use `python3 /skills/weekly-skill/scripts/exp_find.py "keyword|other" --file <name>` and
   `--page <name> N` for the methods/results the plans depend on. Also `cat /skills/weekly-skill/templates/checklist_library.md`
   (the check list you will apply) in the same call.
   **Safety draft (1 reply + 1 call), right after reading.** Many runs on arithmetic-heavy cases die later (a reply
   that hits the token cap, or the 900 s limit), leaving only an empty draft. So first write
   `/app/work/answer_0.json` = `{"summary": "...", "status": {"state": "partial", "reason": "first pass before arithmetic"},
   "first_pass": [{"version", "category", "finding", "source"}]}` with 10-25 findings you can state directly from the text
   you just read (missing controls, items absent from stock, expiry dates, out-of-domain levels, rules that apply,
   unqualified staff, version deltas). No arithmetic and no verdicts in this reply; keep the reasoning to a few lines.
   Then run `python3 /skills/weekly-skill/scripts/exp_finalize.py --profile feasibility` once (ERRORs about missing
   sections are expected). Later answer files replace `summary` and `status`.
3. **Arithmetic sheet (1 reply + 1 call).** Write `/app/work/calc.txt`, then run
   `python3 /skills/weekly-skill/scripts/calc.py`. One line per quantity: `name = expression @ source locator`
   (`python3 /skills/weekly-skill/scripts/calc.py --help` shows the functions: ceil, min/max, date(), wd() working days,
   days_between(), wdays()). Per version, compute what the verdict depends on, from stated numbers only:
   - quantities: samples/cells/runs x replicates, consumables needed vs stock (`ceil` to purchase units);
   - durations: each step's time from the plan or the source (incubation, cycling, reaction, turnaround), runs per batch
     = parallel units / items, batches = ceil(items / units), total duration;
   - dates: order/approval/delivery/training dates -> start -> end. Compare same-day cutoff times explicitly. The weekday helpers count Monday through Friday. Apply any holiday exceptions from the supplied calendar separately. Compare with the window end (`end <= date('...')`);
   - occupancy: compare each uninterrupted run with the actual overlap of the equipment, accessory and qualified operator windows. Apply setup and reference checks again at every required restart. Keep total time, elapsed time and billed time separate. Round each booking or pack at the boundary stated in the contract. If only aggregate capacity is known, record the missing slot confirmation.
   - cost: each priced line qty x unit price, total vs budget, margin;
   - range checks: every comparison of a planned setting with a rating, range, domain, rule limit or capacity is its
     own boolean line (e.g. `v2_speed_ok = 1.25 * 2600 <= 3000 @ instruments.csv L7 (max 3000 rpm)`), so a range claim in the
     review is never decided in your head. Copy the spec cell exactly; a note about one part of a range does not
     restrict the rest of it.
   A number the inputs do not state gets its own line marked `@ ASSUMED: <why>`; never let an assumed number alone
   create a blocker. Write the sheet in one go (no trial sheets, no line-by-line edits); if calc.py prints ERROR lines,
   fix them in one rewrite of calc.txt. At most 2 calc.py runs; a value you notice later goes straight into the answer
   with its formula written out.
4. **Answer part 1 (1 reply) + finalize (1 call).** Write `/app/work/answer_1.json` with `summary`, `status`,
   `checklist`, `verdict`, `recommended_plan` (shape: `/skills/weekly-skill/templates/answer.template.json`; its
   values are invented). Then `python3 /skills/weekly-skill/scripts/exp_finalize.py --profile feasibility` (this already
   yields a valid result.json; ERRORs about sections that belong to answer_2 are expected at this point).
5. **Answer part 2 (1 reply).** `/app/work/answer_2.json` = `conditions`, `time_estimate`, `sample_check`, `risks`,
   `confirmations`, `missing_information`, `assumptions`, `uncertainty`, `change_log`, `contract`.
   `contract` maps every output_contract field to the section name(s) that answer it (e.g.
   `{"basis_and_risks": ["risks", "assumptions"]}`).
6. **Finalize (1 call):** `date -u; python3 /skills/weekly-skill/scripts/exp_finalize.py --profile feasibility --render`
   (drop `--render` if more than 11 minutes have passed since the first `date -u`; the JSON result is what counts).
   Fix ERROR lines and source/quote/number WARNs with small edits, re-run once; remaining issues stay listed in
   `verification`. End with a 3-line summary. The PDF/PNG previews are for human readers: do not open them (this
   model cannot view images; `read_image` fails and wastes time). Check the result with `python3 -c` on result.json.

## What the review must contain

- `checklist`: for EVERY version, rows in all seven categories (`hypothesis_variables`, `controls`,
  `equipment_materials`, `time_cost`, `parameter_range`, `risk_exception`, `ethics_safety`; `samples` when there are
  samples), 10-18 rows per version, following the check IDs of the library. Each row: `id`, `version`, `category`,
  `check` (library ID), `plan_locator` (file + line/section, or "(silent)"), `requirement`, `evidence` (contract /
  stock / rule / source row with its value), `resource_state` for resources (`available`, `outsource`, `purchase`,
  `unavailable`), `verdict` (`pass`, `fail`, `conditional`, `not_stated`, `cannot_determine`), `condition`, `action`
  (fix + owner role + by when), `source`. Numbers in rows cite calc names (`calc: v2_end = 2031-10-17`).
- Look up every instrument, consumable, reagent, sample, person and procedure step each version names in the
  inventory/stock/contract/staff lists: absent = `not_stated` or `purchase`, never assumed in stock. Check expiry vs the
  date of use, ratings/ranges vs the setting, qualification vs the step, every rule in the rules file (each rule = at
  least one row; each rule not shown fulfilled = also a confirmation with owner role, document and lead time).
- Version deltas: a version written as "changes to vN" inherits everything else from vN. For each version say what
  the change fixes and what it breaks (out-of-domain level, capacity, a new hazard, a mismatched control, a changed
  endpoint that invalidates the success criterion). Never claim a version drops something it does not mention.
- `verdict` per version: `feasible`, `conditionally_feasible` or `not_feasible`. Classify every failing row:
  `protocol_edit`, `purchase` (arrival date), `booking`, `substitute` (named in the inputs), `training`, `approval`
  (decision date) = a CONDITION with owner and date. A blocker = nothing the inputs allow fixes it inside the window:
  `{"item", "why_unresolvable", "smallest_unblocking_change", "source"}`. A version is `not_feasible` only because of
  blockers; list its conditions too. Delta versions repeat inherited blockers. Give `earliest_finish` (calc) and the
  window end.
- `recommended_plan`: the version to run (or the minimal repaired version) as an executable plan: `based_on`,
  `changes` (each repair with its reason), `hypothesis`, `variables` (levels inside the domain), `controls`,
  `steps` (with dates/durations from calc), `parameters`, `resources` (state + booking/purchase), `readout_criteria`
  (numeric success/stop rules), `still_missing` (what the experimenter must obtain before starting). If nothing can
  run inside the window, say so and give the closest option.
- `risks`: failure modes relevant to this plan (instrument down, lot/expiry, sample shortfall, out-of-range parameter,
  failed control, late delivery/approval): detection signal, stop rule, fallback, hand-off to a named role.
- Separate stated facts, computed values and your inferences (`basis`: `source` / `computed` / `inference`).
- Never invent prices, specs, dates, approvals or measured values. Missing input = `missing_information` item +
  confirmation item. The case's prices, bookings and scenarios are planning inputs, not quotes, confirmed bookings or
  approvals: say so once in `assumptions`; never present an unconfirmed booking, safety or ethics status as fact.
- One source of truth: each date, count, cost and verdict is stated once and repeated identically elsewhere.
- Status honest: `complete` only when every contract field is answered from the inputs; otherwise `partial` with the
  reason; material missing, cannot-judge and run failure are named separately.

## Files

- `scripts/exp_prepare.py` (inventory, extraction with locators, draft result), `scripts/exp_find.py` (search
  extracts), `scripts/calc.py` (arithmetic sheet with formulas and sources), `scripts/exp_dates.py` (dated chains),
  `scripts/plan_calc.py` (optional: full cost/makespan/domain ledger and grid search when a case asks to optimise
  over a parameter grid), `scripts/exp_finalize.py` (merge, verification, report), `scripts/exp_lib.py` (loaders).
- `templates/checklist_library.md` (check IDs, decision rules, basis types), `templates/answer.template.json`
  (answer shape, invented values), `templates/model.template.json` (plan_calc input shape). `README.md`: usage outside
  this harness, method, limits, maintenance. `examples/minimal/`: an invented example, labelled as an example.
