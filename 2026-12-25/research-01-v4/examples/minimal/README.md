# EXAMPLE (synthetic, invented content; illustrative only)

Input shape: `input/case.json` + `input/sources/*.md` + `input/records.json` (Crossref-like list).
Run the full end-to-end pipeline in a temporary directory:

    python3 run_example.py

This runs `rk_prepare.py -> rk_find.py --plan -> rk_calc.py -> rk_finalize.py` and asserts 0 errors,
2/2 verified evidence rows, `claim_ledger.json`, `evidence_matrix.json`, and `calculations.json`.
`example_files.md` shows the compact agent-written files and an excerpt of the resulting report.
All names, numbers, and DOIs here are invented placeholders.
