# Validation and limits

## What can be re-run

- `docs/USAGE.md` (Self-test) builds the synthetic example in `examples/minimal/` and states the expected check result:
  no ERROR, 4/4 source claims verified, planning units 50/50.
- Every build writes `check_report.md/json`: body size against the ordered range, source claims verified verbatim,
  numbers without a source, planning units against the cap, months, goals and the build history.

## What the checks guarantee

1. **A valid record early.** `gp_prep.py` saves a `result.json` skeleton with every `output_contract` key before any
   drafting; each build overwrites it, so an interrupted run leaves an honest partial result.
2. **Supporting files from one source.** `evidence_map.csv`, `plan_matrix.csv`, `change_log.md` and the plan appendix of
   the clean draft are generated from the same ids as the text.
3. **Checkable quotes.** Each source claim carries the file, the block and an exact quote found in the material.
4. **Plan closure.** Goals, work packages, milestones and metrics are matched; months and units are checked; each metric
   needs a decision rule (`criterion:`); traceability is refused as a research goal (META_GOAL).

## Limits

- The checks cover traceability and consistency. Scientific merit, novelty and style need a human reader.
- Development runs were few and their wall time varied with the speed of the model. The time guard (stop fixing after
  600 s, finalize with open issues listed) is the fallback.
- Sections can still be thin and criteria can still lack a numeric threshold; the draft is a starting point for the
  applicant.
- Previews render only with `--final`, after `result.json` is saved, within a 40 s budget; without renderers only the
  PDF/PNG/docx previews are missing.
