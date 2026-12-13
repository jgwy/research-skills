# 实验方案可行性评估 (experiment plan feasibility review) - experiment-feasibility-review 2.0.0

Reviews each version of a proposed experiment plan against the inventory, booking calendar, prices, samples and ethics/safety rules: a seven-category checklist where every check cites the plan section and the evidence row, resource states (available / outsource / purchase / unavailable), an arithmetic sheet of every date, capacity and cost number (calc.py), and a per-version verdict (feasible / conditionally feasible with named conditions / not feasible) that never treats "not written" as "satisfied".

## A practical starting point

[Try the optical tile booking example](examples/minimal/EXAMPLE.md). It includes the full offer, a dated calculation sheet, a cost model for three alternative schedules and a decision when the first opening slips. The two split plans take the same total instrument time and incur different charges.

## When to use / not to use

- Use: one case = a research goal or result set plus its materials (scientific source, organizer resource/price/booking
  contract, parameter domains, candidate plan versions, data files), and an output contract.
- Not for: literature review, full statistical modelling, manuscript writing, or replacing a safety/ethics review.
  The skill marks those as confirmation items instead of deciding them.

## Inputs

`/input/case.json` (any of: `case_id`, `task_instruction`, `materials`, constraints, `output_contract` as a dict,
list or JSON-schema) plus any files under `/input` (PDF, DOCX, XLSX/XLS, CSV/TSV, JSON, MD/TXT, MATLAB `.m`/`.mat`).
Nothing is assumed from file names; every file is read.

## Usage (inside the DeepSeek harness the agent follows SKILL.md)

```bash
S=/skills/weekly-skill/scripts
python3 $S/exp_prepare.py --input /input --work /app/work --out /app/output   # inventory + extracts + draft result
python3 $S/exp_find.py "keyword" --file <name>                                  # search extracts with locators
python3 $S/calc.py /app/work/calc.txt                                              # arithmetic sheet: name = expr @ source
python3 $S/plan_calc.py --model model.json                                         # optional full ledger / grid search
python3 $S/exp_finalize.py --profile feasibility                                  # merge, verify, write result.json
```

Outside the harness pass other paths (`--input DIR --work DIR --out DIR`); the scripts are stdlib Python 3.8+.
Optional: PyMuPDF or poppler `pdftotext` (PDF), openpyxl or pandas (workbooks; a stdlib xlsx reader is built in),
scipy (`.mat`), pandoc (HTML report). Every optional dependency has a fallback or a reported warning.

## Outputs (`/app/output`)

- `result.json`: `case_id`, every output_contract field (mapped from the answer sections), all sections, `computed`
  (ledger or profile), `status` (`complete` / `partial` / `blocked` + reason), `sources`, `verification`
  (sources resolve to input files, quotes verbatim, stated totals vs ledger, required sections), `run_record`.
- `report.md` / `report.html`: the same content for reading.
- `calc_sheet.md` records the arithmetic and sources. The optional plan calculator also writes `plan_ledger.md` and `plan_ledger.csv`.

## Method

1. Inventory and extraction with stable locators (page, line, sheet row, JSON path).
2. Apply the check library (`templates/checklist_library.md`: seven categories, check IDs, decision rules, basis type
   per check) to every version, and write the numbers each verdict depends on as an arithmetic sheet (`calc.py`:
   one named formula per line with its source; working-day and calendar-day date functions). A full model
   (`plan_calc.py`) is optional for grid optimisation.
3. Compute deterministically: cost = sum(qty x unit price) + fixed costs; makespan = longest dependency chain with
   waits, lead times and booking starts; domain/constraint checks with margins; weighted scores with weight
   sensitivity; feasible-grid enumeration, Pareto front and space-filling design.
4. The agent writes the judgement sections against a fixed template; every item carries a locator.
5. The finalizer verifies and assembles the result; defects are listed, not hidden.

## Failure handling

Missing case.json or contract: the draft still has `case_id` and the task.md output table. Unreadable file: listed
as a warning, the run continues. Missing price/parameter/approval: recorded in `missing_information` and
`confirmations`, never estimated silently. Conflicting constraints / no feasible option: `status` `blocked` or
`partial` with the binding constraint and the closest option. Calculator input errors are printed with the fix.

## Self-check

Run `exp_finalize.py`: zero ERROR lines, warnings read and either fixed or explained. Re-run the calculator after
any model change; the report numbers must match the ledger.

## Limits

Planning prices and bookings in a case are planning inputs, not quotes; the skill does not certify safety or
ethics; response predictions are only as good as the case's own data (nearest measured point or a stated relation).

## Maintenance

Version 2.0.0 (2.0: arithmetic sheet calc.py, check library, recommended executable plan; 1.0: ledger-first workflow). Files: `SKILL.md` (agent procedure), `scripts/`, `templates/` (answer/model shapes with invented
values), `examples/minimal/` (invented example, not a real case).
