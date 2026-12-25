# Minimal Example (EXAMPLE ONLY: synthetic optical-coating case, not a real lab or formal case)

Run:
```bash
python3 scripts/plan_audit.py calc examples/minimal/spec.example.json --work /tmp/v3_ex_w --out /tmp/v3_ex_o
python3 scripts/plan_stats.py paired --n 3 --delta 1.5 --sd-diff 0.6 --alpha 0.05
```

Expected:
- `V1` infeasible (`light_h=20` outside `[8, 12, 16]`, missing `POS_CTRL`, bill parity omits `LABOR`).
- `FINAL` conditional (`1310 CNY`, `102 h`, `optimal_in_model`, critical path `S1 -> S2 -> S3`, 0 hard problems).
- Exact paired noncentral-t power at `n=3, d=2.5, alpha=0.05`: `0.6192` (matches `scipy.stats.nct`).
