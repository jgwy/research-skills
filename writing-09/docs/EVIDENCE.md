# Validation and limits

## What can be re-run
- `examples/minimal/`: the commands in its README run rd_init, rd_ledger, rd_check and rd_finalize on invented data;
  the README lists the expected audit counts and the excerpt to compare with.
- For every case `verification_report.md` lists that run's number audit, quote verification and constraint checks.

## What the checks do
- Numbers: each number of the text is searched in the fact base at its written precision (anchored facts first). If it
  is not found, sums, differences, ratios and % changes of anchored values are tried (W-NUM-DERIVED); otherwise it is
  E-NUM-UNTRACED. Not checked: figure labels, citations, years in parentheses, ordinals, names such as IL-6; integers
  0-10 that no source contains are only counted as small integers.
- Claims, by English and Chinese word lists: 'significant' without a significant anchored finding and without a P value
  in the sentence; a sentence anchored to a non-significant finding that uses a difference word without a negation; an
  unhedged causal verb anchored to a SIG-OBS, NS, NO-TEST or FIG-ONLY finding; a citation that is not in the reference
  list; a unit from a fixed list that occurs nowhere in the materials.
- Quotes: for numeric facts of the evidence map whose value is in the sentence, the quote is compared with its source
  unit after whitespace normalisation; a failed comparison is marked `quote_verified: false`, not removed.
- Recomputation: for raw CSV/XLSX tables with at least three data rows (not tables inside paper paragraphs), a reported
  mean difference that differs beyond rounding, or an F, H or Pearson r that differs beyond rounding and 1 %, becomes a
  CONFLICT item when the script can pair the statement with a column. Other statistics (t, P, CI, SD, ...) are not
  compared with the raw data.
- `status` is `complete` only with a Results and a Discussion heading, no audit error and no FAIL in the checks.

## What they do not do
- The audit is lexical: it finds the listed patterns, not every misstatement. A matched number can still be described
  wrongly, or equal an unrelated value (`W-NUM-OFFANCHOR` narrows this).
- The choice of findings, the interpretation and the quality of the discussion are the writer's; tiers trust the P
  values and design words in `findings.json`.
- Raster figures give OCR text only; values read from vector charts are approximate.
- Other limits: `docs/USAGE.md`.
