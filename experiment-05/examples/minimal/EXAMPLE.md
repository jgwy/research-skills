# Minimal example (EXAMPLE ONLY: invented numbers, not a real case)

`python3 ../../scripts/data_profile.py table example_table.csv --group group --id well`
(the script writes to /app/work and /app/output; set `EXP_WORK` / `EXP_OUT` for other folders).

Illustrative reading (EXAMPLE): group test median 0.70 vs ref 0.50; well B4 = 0.31 is a strong outlier within its group
(|robust z| > 3.5 and outside 3xIQR). The answer then lists B4 under `anomalies` with the rule, ranks causes
(pipetting, edge effect, contamination) with supporting/excluding evidence from the inputs, and gives verification
steps (re-read the raw plate file row B4, check the plate map, repeat the well).
