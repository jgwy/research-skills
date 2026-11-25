# EXAMPLE (synthetic, invented content; not a formal case and not a case result)

Input shape: `input/case.json` + `input/sources/*.md` + `input/records.json` (Crossref-like list).
Run (from this folder):

    python3 ../../scripts/rk_prepare.py --profile trend --input input --work /tmp/ex/work --out /tmp/ex/out
    # write /tmp/ex/work/screening.json, evidence.json, synthesis.json (see example_files.md)
    python3 ../../scripts/rk_finalize.py --profile trend --work /tmp/ex/work --out /tmp/ex/out

`example_files.md` shows what the three agent-written files look like for this toy input, and an excerpt of the
resulting result.json. All names, numbers and studies here are invented placeholders.
