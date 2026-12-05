# Validation and limits

## Checked by the scripts
- `ground.py`: every number of every manuscript sentence against all material units (exact, rounded, percent/fraction);
  unmatched numbers are tested as a difference (when the sentence compares) or a ratio/percent (when the number is a
  % or a times/fold value) of two values in the best-matching units, and the formula is reported; scope, causal and
  rationale words absent from the matched source text; sentences with word overlap < 0.2 with every unit.
- `read_material.py`: indexes the material types listed in README; reports figures without images, missing files,
  bibliography entries with missing fields, PDFs without a text layer.
- `check_result.py`: result.json against the case's output_contract and the docx.

## Not checked
- Meaning: a sentence with the right words and numbers can still misread its source.
- Prose quality, argument, citation-claim fit beyond word overlap.
- Figure pixels.

## Self-test
`bash tests/selftest.sh`: the reader prints unit ids and writes nothing to the output directory; the clean synthetic
manuscript has no unsourced numbers (its 74% is recognised as a derived percent change); a seeded wrong value (0.09)
and seeded causal wording (therefore, because, every) are flagged.
