# Minimal example (EXAMPLE ONLY: invented case, not a real lab)

Input: `case.example.json` (instruction + output_contract) and a contract the model cites as `example_contract.json`.
Model: `model.example.json` (one plan V1: sow, incubate 96 h, count).

Run: `python3 ../../scripts/plan_calc.py --model model.example.json --out /tmp/ex_out --work /tmp/ex_work`

Illustrative output (EXAMPLE):
```
- V1 v1: cost 1220.0 CNY, makespan 101.0 h, labor 5.0, verdict conditional
    CONDITION CHAMBER: bookable
```
Ledger lines: SEEDS 2 pack x 30 = 60; LABOR 2 h x 40 = 80; CHAMBER 96 h x 10 = 960; LABOR 3 h x 40 = 120; total 1220.
(Same numbers as the script prints.)
Then the agent writes answer_1.json / answer_2.json (see ../../templates/answer.template.json) and runs
`exp_finalize.py --profile <profile>`, which maps the sections onto `plan`, `basis_and_risks`, `confirmations`.

## Arithmetic sheet (version 2 workflow, EXAMPLE)

`calc.example.txt` shows the sheet the agent writes in step 3 of SKILL.md: one named formula per line with its source.
Run `python3 ../../scripts/calc.py calc.example.txt --out /tmp/ex_out --work /tmp/ex_work`. Illustrative output (EXAMPLE):
```
v1_seed_packs = 3    [ceil(v1_dishes * 25 / 50)]
v1_end = 2030-01-11    [window_start + days(4)]
v1_in_window = True    [v1_end <= window_end]
v1_cost = 1050    [v1_seed_packs * seed_pack_price + v1_chamber_h * chamber_price_h]
```
Each value lands in `calc_sheet.md` (output) and in `result.json` under `computed.arithmetic`, so every number in the
review can be traced to its formula and input locator.
