# Minimal Example (EXAMPLE ONLY: invented optical-coating case, not a real lab or test case)

- `case.example.json`: synthetic instruction and `output_contract` (`plan`, `basis_and_risks`, `confirmations`).
- `model.example.json`: two candidate plans (`V1` flawed, `FINAL` revised) sharing an exclusive test chamber (`CHAMBER`) and operator (`LABOR`) with finite booking windows and reagent lead time.
- `answer.example.json`: compact illustrative structured output matching `templates/answer.template.json`.

## Run

```bash
python3 scripts/plan_calc.py --model examples/minimal/model.example.json --work /tmp/exp01_ex_work --out /tmp/exp01_ex_out
python3 scripts/plan_stats.py paired --n 3 --sd-diff 0.12 --alpha 0.05 --power 0.80
```

Expected highlights from `plan_calc.py`:
- `V1` (`v1`): fails `POS_CTRL` (missing positive control run) and `PAR_LIGHT` (`light_h=20` outside `[8, 12, 16]`, nearest `16`); bill-parity warning flags omitted `LABOR` line.
- `FINAL` (`final`): clamps `light_h=16`, adds costed positive-control + blank runs, schedules `CHAMBER` and `LABOR` inside their exclusive windows, reports `optimal_in_model`, critical path, total cost, and zero hard problems.
