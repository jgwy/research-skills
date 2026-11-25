# Validation and limits

## What can be re-run
- `examples/minimal/` (invented data) ships its input, ledger (`work/elements.json`) and sections; the commands in its
  README run the four scripts, and the README shows the output to compare with.
- For every case `verification_report.md` lists that run's number audit, locator check, coverage of the six elements
  and the length/language checks; `result.json` repeats the counts in `run_report`.

## What the checks do
- me_init.py compares parameters of the same normalised name and compatible scope across structured files (config,
  log, code, notes); different values are printed as CONFLICT. Prose values that equal no structured value are CHECK items.
- me_ledger.py prints an E- line for a locator that does not exist (except `author`) and for a number in a `value`,
  `size`, `split` or `version` field that the cited sources do not contain. Steps, limitations, questions, changes and
  other fields are not value-checked; status `derived` gives a warning; codes that mix letters and digits are skipped.
  These E- lines are a fix list: they do not change the final `status`.
- me_check.py searches each number of the chapter in all sources. Skipped: figure labels, citations, years in
  parentheses, names such as B12 or IL-6, URLs and ids. Integers 0-12 that no source contains are only counted as
  small integers. Other numbers found nowhere give E-NUM-UNTRACED or E-DRAFT-VALUE (W-DRAFT-QUOTED where a draft value
  is quoted to explain a correction). Outside tables, a number next to a parameter word must come from a source with
  the same kind of word (E-PARAM-UNSUPPORTED; integers up to 3 exempt).
- Units from a fixed list must occur in the materials (common one-letter units and min are exempt). An element
  with neither a heading nor at least three matching words gives E-COVERAGE. If the ledger has open items and the text
  has no confirmation mark at all, one warning is given.
- Tables inserted through placeholders are generated from the ledger; tables typed by hand are only audited.
- `status` is `complete` only with a non-empty chapter, no me_check.py error and no FAIL in the checks.

## What they do not do
- They do not show that the list of steps, parameters and limitations is complete, or that a step order is right.
- They do not find every conflict: scope matching is heuristic, and prose-to-prose contradictions rely on reading.
- They do not decide which of two conflicting values is correct: the writer keeps both and asks the author.
- A number is matched by value, so an equal number with another meaning can pass.
- Other known limits: `docs/FAILURE_MODES.md` and the last part of `docs/METHOD.md`.
