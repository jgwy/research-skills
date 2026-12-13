# EXAMPLE (synthetic, invented content; illustrative only)

Input shape: `input/case.json` (question, protocol with databases, years, language, inclusion/exclusion clauses,
output_contract) + `input/sources/*.md` (full texts) + `input/records.json` (Crossref-like record list; record R3
has no full text). Run from this folder:

    python3 ../../scripts/rk_prepare.py --profile sr --input input --work /tmp/ex/work --out /tmp/ex/out
    # (optional) search plan over the full texts, one regex per concept block, run in one call
    echo '[{"id":"Q1","topic":"outcome Y","query":"outcome Y|Y level","scope":"all"}]' > /tmp/ex/work/search_plan.json
    python3 ../../scripts/rk_find.py --plan --work /tmp/ex/work
    # write /tmp/ex/work/screening.json, evidence.json, synthesis.json (copies in example_files.md)
    python3 ../../scripts/rk_live.py --work /tmp/ex/work             # optional, needs network; recorded either way
    python3 ../../scripts/rk_finalize.py --profile sr --work /tmp/ex/work --out /tmp/ex/out

Expected: `status=complete | evidence 3/3 verified | claims 1/1 linked | screened 3 | errors 0 | warnings 0`, and
in /tmp/ex/out: result.json, report.md/html, evidence_matrix.csv, screening_log.csv (with the second-screener
columns), verification.json, tool_log.json. Try a defect to see the checks work: change R1's `criterion` to
`IC1` only, or drop IC2 from `criteria`, or add `AND ("system Z")` to the search string, and run finalize again.
