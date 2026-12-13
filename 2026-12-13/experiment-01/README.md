# 实验方案生成与优化 (experiment plan generation and revision) - experiment-plan-generator 1.1.0

Turns a research goal, its scientific source, the organizer resource/price/booking contract, finite parameter domains and versioned candidate plans into one executable, schedulable plan: testable hypotheses, operationally defined variables, controls matched to confounders, steps bound to equipment and parameters inside their domains, a computed cost/time ledger (plan_calc.py), readouts with acceptance criteria, risks with stop-loss and fallbacks, and confirmation items.

## When to use / not to use

- Use: one case = a research goal or result set plus its materials (scientific source, organizer resource/price/booking
  contract, parameter domains, candidate plan versions, data files), and an output contract.
- Not for: literature review, full statistical modelling, manuscript writing, or replacing a safety/ethics review.
  The skill marks those as confirmation items instead of deciding them.

## Inputs

`/input/case.json` (any of: `case_id`, `task_instruction`, `materials`, constraints, `output_contract` as a dict,
list or JSON-schema) plus any files under `/input` (PDF, DOCX, XLSX/XLS, CSV/TSV, JSON, MD/TXT, MATLAB `.m`/`.mat`).
Nothing is assumed from file names. Every file is listed; in a folder with more than 12 files of one type only the first
is extracted, the rest are counted in a WARN line and in the result's `uncertainty`.

## Usage (in an agent harness the agent follows SKILL.md)

```bash
S=/skills/weekly-skill/scripts
python3 $S/exp_prepare.py --input /input --work /app/work --out /app/output   # inventory + extracts + draft result
python3 $S/exp_find.py "keyword" --file <name>                                  # search extracts with locators
python3 $S/plan_calc.py ...                                                           # deterministic computation
python3 $S/exp_finalize.py --profile generate                                  # merge, verify, write result.json
```

Other paths: `exp_prepare.py` and `exp_finalize.py` take `--input --work --out`, `plan_calc.py` takes `--model --work
--out`, `exp_find.py` reads `EXP_WORK`. The scripts are stdlib Python 3.8+.
Optional: PyMuPDF or poppler `pdftotext` (PDF), openpyxl or pandas (workbooks; a stdlib xlsx reader is built in),
scipy (`.mat`), pandoc (HTML report). Every optional dependency has a fallback or a reported warning.

## Outputs (`/app/output`)

- `result.json`: `case_id`, every output_contract field (mapped from the answer sections), all sections, `computed`
  (ledger or profile), `status` (`complete` / `partial` / `blocked` + reason), `sources`, `verification`
  (sources resolve to input files, quotes verbatim, stated totals vs ledger, required sections), `run_record`.
- `report.md` (and `report.html` when pandoc is present): the same content for reading.
- `plan_ledger.md` + `plan_ledger.csv`: every computed number with its formula.

## Method

1. Inventory and extraction with stable locators (page, line, sheet row, JSON path).
2. Encode the inputs as a model in three short files written one per reply: `model.json` (resources with
   prices/status/capacity/lead time, finite parameter domains, constraints: transcription only),
   `model_candidates.json` (candidate plans as written) and, after the first ledger, `model_final.json` (the revised
   plan). `plan_calc.py` merges every `model_*.json` next to `model.json`. Short replies keep each model response well
   under the harness's per-reply token cap (a reply that reaches the cap ends the run).
3. Compute deterministically: cost = sum(qty x unit price) + fixed costs; makespan = longest dependency chain with
   waits, lead times and booking starts; domain/constraint checks with margins; weighted scores with weight
   sensitivity; feasible-grid enumeration, Pareto front and space-filling design.
4. The agent writes the judgement sections against a fixed template; every item should carry a locator (the finalizer warns).
5. The finalizer verifies and assembles the result; defects are listed, not hidden.

## Failure handling

Missing case.json or contract: the draft still has `case_id` and a status, and `exp_finalize.py` adds a default output table. Unreadable file: listed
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

Version 1.1.0 (1.1.0: three-file model encoding and a one-decision-per-reply rule; 1.0.0: first release). Files: `SKILL.md` (agent procedure), `scripts/`, `templates/` (answer/model shapes with invented
values), `examples/minimal/` (invented example, not a real case).
