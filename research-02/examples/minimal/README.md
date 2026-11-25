# EXAMPLE (synthetic, invented content; illustrative only)

Input shape: `input/case.json` + `input/sources/*.md` + `input/records.json` (Crossref-like list).
Run (from this folder):

    python3 ../../scripts/rk_prepare.py --profile deep --input input --work /tmp/ex/work --out /tmp/ex/out
    # optional search plan (invented): one regex per facet, run over every source in one call
    echo '[{"id":"Q1","topic":"outcome Y","query":"outcome Y|Y level","scope":"all"}]' > /tmp/ex/work/search_plan.json
    python3 ../../scripts/rk_find.py --plan --work /tmp/ex/work      # -> search_runs.json + coverage matrix
    # write /tmp/ex/work/screening.json, evidence.json, synthesis.json (see example_files.md)
    python3 ../../scripts/rk_finalize.py --profile deep --work /tmp/ex/work --out /tmp/ex/out

`example_files.md` shows what the three agent-written files look like for this toy input, and an excerpt of the
resulting report. All names, numbers and studies here are invented placeholders.
