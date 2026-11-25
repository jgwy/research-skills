# Validation and limits

## What can be verified by running the kit

- The example in `examples/minimal` (synthetic material) runs end to end with the commands in `README.md`: `build`
  reports 0 audit errors and status `completed`, and `check` prints PASS for the contract fields, case id, inline text
  and files. `example-output/` holds one such run.
- Every `build` recomputes the audit and writes it to `audit_report.json`; `result.json` carries the audit rounds
  (`run_report`), the number of evidence quotes verified as substrings of their source paragraph
  (`quote_verification`), unresolved errors (`change_log.unresolved`) and heuristic warnings
  (`change_log.heuristic_flags_for_review`).

## What the audit checks

| check | result |
|---|---|
| a number that occurs nowhere in the source and is not declared as derived | ERROR |
| a figure or table number the source does not have | ERROR |
| length outside the requested window, a required section missing, no limitation statement, placeholder text, a case-file id in the reader text | ERROR (length: a warning when only slightly over) |
| a forbidden variant of a locked term | ERROR |
| a dropped qualifier, causal wording the source sentence lacks, overclaim words, unexplained abbreviations | WARN |
| a percentage whose table pair names another control; a source value wrongly called inconsistent; intervals from different model columns | WARN |

`preserved_facts.key_claims_and_qualifiers` lists conclusions and limitations with the verbatim source quote;
`source_conclusions_and_limits_not_linked` lists source sentences without a link of their own in the new text.

## Limits

- Links between text and source rest on matching numbers and on the writer's own tags. A sentence without numbers and
  without a tag is not linked, and a number can match the wrong paragraph; quotes are there so that a person can see it.
- Kind and strength labels and the WARN checks are keyword based (Chinese and English) and can be wrong either way.
- The kit does not judge writing quality or whether the source itself is right.
- Scanned pages need OCR, which is a manual step; layout and figures are not interpreted.
- The only material shipped for testing is the synthetic example; behaviour on other genres, languages and layouts is
  not shown by it.
