# Validation and limits

## What can be re-run

- `python3 scripts/bt.py selftest`: unit tests of every checker, the segmenter, the batch planner, the budget guard
  and the docx writer on known-good and known-bad pairs.
- `examples/minimal/README.md`: a synthetic four-paragraph text taken through prepare, glossary, next, check, fix and
  finalize. The first draft drops one hedge; the checker reports it, the correction clears it.

Development runs covered full papers and excerpts, English to Chinese, with and without a supplied glossary. Each run
leaves its own record in `qa_report.md` and `change_log.md` (units translated, numbers, units, citations and locked
terms preserved, errors before and after correction).

## What the checks guarantee

- Coverage: every in-scope unit is translated or reported as pending.
- Invariants: numbers, units, citations, comparison operators, hedges, negation, causal wording and locked terms are
  compared unit by unit; a waived flag becomes a human-confirmation item.
- Inputs: reference lists are kept verbatim, glossary header rows are detected, and supplied duplicates are reported as
  a glossary conflict.
- Size: `result.json` is kept under 300 KB; compaction is recorded in `run_report`.

## Limits

- The checks are surface-level. They catch lost facts and polarity, not every mistranslation; a human should read the
  bilingual table.
- Material shapes differ between users. PDF, DOCX, HTML and TXT inputs are supported and missing text layers are
  reported; material.json with paragraph ids is the path that was exercised most.
- Scanned PDFs need tesseract; previews need LibreOffice or PyMuPDF.
- No repeat-spread estimate is available; output quality depends on the model that writes the translation.
