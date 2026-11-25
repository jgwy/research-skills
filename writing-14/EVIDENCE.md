# Validation and limits

## What can be re-run
- `examples/minimal/README.md`: a synthetic brief and draft go through `prep.py` and `finish.py`; the expected end state
  is `status=complete errors=0`.
- Every run writes `check_report.md/json` (all checks and their history) and `run_manifest.json`.

## What the checks report
- `result.json` is written with every `output_contract` key by the first script call and rewritten at each check.
- Reported as errors (status partial while any remains): unknown ids, source numbers outside the cited unit, longer
  English quotations that are not verbatim, money amounts when the brief gives no budget.
- The brief's period, budget, people, length and counts are read from case.json and any guide file; what is not given
  is reported if the confirmation list does not ask for it.

## Limits
- Development runs were few and single draws; wall time depends on the speed of the model.
- The checks verify citations, numbers, structure and the brief's envelope. They cannot judge the research idea or
  prove that a paraphrase is faithful. Misread comparison groups remain possible; the review sheet helps one reading
  pass but does not decide.
