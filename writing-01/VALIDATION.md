# Validation and limits

## Checked by the scripts (deterministic; `scripts/check.py`, run inside `scripts/build.py`)
- Every number in the draft against the anchored material units: exact, rounded, unit mismatch or unsourced. A number
  found in another unit is re-anchored automatically and marked in the evidence map.
- `{{calc}}` expressions are re-evaluated and their operands must be sourced.
- Anchor ids, citation ids and DOIs must exist in the material; a citation is compared with the citation markers of
  the anchored source paragraph, when that paragraph has any.
- Required sections, length range, captions and table rows of cited figures and tables, abstract/conclusion numbers
  missing from the body, placeholders, causal or novelty wording absent from the source, undefined acronyms.
- Quotes in the evidence map are sentences selected by the script from the normalised (NFKC) unit text, cut at 200
  characters; a task requirement is quoted as "(task requirement)".

## Not checked
- Scientific correctness and whether a sentence interprets its source correctly.
- Interpretive sentences (`{{inference}}`) beyond numbers and wording flags.
- Figure pixels; prose quality and argument.

## Known failure modes
- Numbers written as words are not audited; integers 0-10 without a unit are treated leniently.
- Units are compared only when written next to the number.
- With no citation markers in the anchored source, citation binding is not checked and nothing is printed.
- Length, section and language requirements are parsed by patterns; compare the printed plan with the request.
- A long draft written in one reply can be cut off, and repeated fix rounds cost time: split the draft into two files
  and keep to one fix round. result.json exists from intake onward and states its status.

## Self-test
`bash tests/selftest.sh` runs the synthetic example: the clean draft must give 0 errors, the seeded errors
(E-NUM-UNSOURCED, W-REANCHORED, E-CITE-ID, E-UNIT) must be detected, and result.json must hold every contract key.
