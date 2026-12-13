# Minimal example (EXAMPLE ONLY: invented case, not a real case, not a real lab)

Input: `case.example.json` (instruction + output_contract) and a contract the model cites as `example_contract.json`.
Model: `model.example.json` (one plan V1: mount coupons, observe for 96 h, measure transmission).

Run: `python3 ../../scripts/plan_calc.py --model model.example.json --out /tmp/ex_out --work /tmp/ex_work`

Illustrative output (EXAMPLE):
```
- V1 v1: cost 1220.0 CNY, makespan 101.0 h, labor 5.0, verdict conditional
    CONDITION CHAMBER: bookable
```
Ledger lines: FILMS 2 pack x 30 = 60; LABOR 2 h x 40 = 80; CHAMBER 96 h x 10 = 960; LABOR 3 h x 40 = 120; total 1220.
(Same numbers as the script prints.)
Then the agent writes answer_1.json / answer_2.json (see ../../templates/answer.template.json) and runs
`exp_finalize.py --profile <profile>`, which maps the sections onto `plan`, `basis_and_risks`, `confirmations`.
