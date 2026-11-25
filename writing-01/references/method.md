# Method: evidence-locked drafting

## Problem
A general LLM agent asked to "write a paper from this material" produces fluent text whose numbers, units, sample
sizes, citations and declarations cannot be traced: it rounds or swaps values, attaches references that the source
paragraph never cited, invents DOIs or statements (data availability, ethics), turns correlations into causes, and
returns an outline or a single Markdown blob with no record of what came from where. Reviewers then have to re-check
every sentence by hand.

## Idea
Make provenance part of the writing format and let deterministic scripts do the checking:

1. **Index** (`intake.py`): every material unit (paragraph, table, caption, reference, case requirement) gets an id;
   ids supplied with the case (`M01-P012`) are kept verbatim. Numbers and references are inventoried (`facts.csv`,
   `references.json`). Requirements (sections, length, required files, language, citation style) are extracted
   from the case into `plan.json`.
2. **Anchored drafting** (the agent): each factual span ends with `{{unit-id}}`; derived values carry their formula
   `{{calc: a/b = c | unit}}`; interpretation, plans and missing items are typed (`{{inference}}`, `{{plan}}`,
   `{{gap: ...}}`); citations are ids `[@Rn]`, never free text.
3. **Verify** (`check.py`):
   - number audit: every number in a span is matched against the numbers of its anchored units (exact, rounded,
     percent-scaled, unit mismatch); if absent, all other units are searched: a number found elsewhere is
     re-anchored automatically (bookkeeping is the script's job; the evidence map marks it), a number found
     nowhere is *unsourced* (an error); `{{calc}}` expressions are re-evaluated with exact fractions and their operands must be sourced;
   - claim-citation binding: a citation `[@Rn]` is accepted when reference n is cited inside the anchored source
     paragraph (`[n]`, `[n,m]`, `[n-m]`); otherwise it is flagged as possibly decorative or mis-attached;
   - structure: required sections present and non-empty, length range, abstract/conclusion numbers repeated in the
     body, undefined acronyms, causal or novelty wording not present in the source, placeholders, foreign DOIs.
4. **Render and record** (`build.py`): clean manuscript (Markdown + Word with real heading styles, captions, tables,
   figures) and a PDF/PNG preview (LibreOffice, else PyMuPDF, else pandoc; a Chinese preview is rejected if it lost
   its CJK glyphs), an annotated manuscript, `evidence_map.csv/json` with source quotes selected by script
   (sentences of the normalised unit text, cut at 200 characters), `preserved_facts.json`, `change_log` (actions per section,
   checker runs, decisions, conflicts, gaps, human-confirmation items, unresolved errors, constraint checklist with
   PASS/FAIL), a sentence diff in revise mode, and `result.json` with every `output_contract` key.

## Why it helps
- 写得实 / correctness: unsourced or mis-anchored numbers are errors the agent must fix before finishing.
- 引得对: citations can only be ids from the material list, rendered verbatim; binding to the source paragraph's own
  citation markers catches mis-attached references.
- 全得起来: required sections and declarations come from the case and are checked; missing material becomes a visible
  placeholder plus a human-confirmation item instead of an invention.
- 改得动: Word/Markdown with heading levels, numbered citations and captions; every claim traceable via the evidence map.

## Limits (known)
- Numbers written as words ("three specimens") are not audited; integers 0-10 without unit are treated leniently.
- Units are compared only when written next to the number; units given in table headers are checked by presence.
- Claim-citation binding is only as good as the source paragraph's own citation markers; with no markers the
  binding is not checked.
- Figure pixels are not read by the scripts; figure statements must come from captions/text or be marked as gaps.
- Quality of prose and argument still depends on the model; the scripts guarantee traceability, not style.

## Self-check (for maintainers)
`bash tests/selftest.sh` runs intake -> check -> build on `examples/minimal/` and asserts that the seeded errors
(an unsourced number, a wrong anchor that gets auto-corrected, an unknown citation, a unit mismatch) are caught and that result.json has every contract key.
