# Validation and limits

## What can be verified by running the kit

- `bash tests/selftest.sh` runs the kit on the synthetic example in `examples/minimal` in a temporary directory. It
  passes when `build` reports no error, the status is `complete` or `completed_with_open_items`, the letter and the
  revised manuscript are inline in result.json, every change location is found verbatim in the revised text, and
  accepting all revisions in the tracked DOCX gives the revised manuscript.
- `build` recomputes its checks on every run and writes the outcome to `result.json` (`verification`,
  `status_detail`, `coverage`) and to the files it names.

## Problem addressed and the check that looks for it

| problem | check in `build` |
|---|---|
| a comment or parsed sub-request without a decision | ERROR |
| an accepted or partly accepted comment with no applied edit and no reason | ERROR |
| procedural facts stated as done ("approval was obtained", "a test was performed") that the baseline does not state | ERROR, English and Chinese patterns |
| declarations or release promises the material does not state | ERROR, English and Chinese patterns |
| revision commentary inside the manuscript text | ERROR, English and Chinese patterns |
| a reply that claims a section was shortened while it grew | ERROR from the section lengths |
| a new section out of numbering order | ERROR |
| a comment about an absent item answered as a refusal | ERROR: must be a clarification |
| a "throughout" or "use X instead of Y" change while the old wording remains | ERROR |
| a supplementary item cited as present when the material has none | ERROR |
| tool names in the letter | ERROR |
| a rebutted premise repeated in new text | WARN |
| numbers in new text that occur nowhere in the material | WARN |
| `accept` although evidence is still to be supplied | WARN |

## Status

`complete` needs all comments answered, no build error and nothing open. Evidence the authors must supply, absent
material, placeholders, unresolved items, items for human confirmation, conflicts left to the editor and DOCX files that could not be
built give `completed_with_open_items`, with `status_detail.open_items`. An unanswered comment or a build error gives
`partial`.

## Limits

- The checks are deterministic; most are keyword based (English and Chinese). They can miss a problem or flag a
  correct sentence, and they do not judge whether a scientific answer is right.
- Prose claims inside an answer ("we removed the sentence") are not compared with the text sentence by sentence.
- Comment parsing is heuristic; ids it misses can be added in the plan files.
- result.json is kept under 60 KB: for long manuscripts the inline text is reduced to the sections with edits and, if
  needed, cut with a note; the full texts are always in the separate files.
- The only material shipped for testing is the synthetic example; behaviour on other layouts is not shown by it.
