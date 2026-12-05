# Validation and limits

## Re-runnable checks

- `python3 tests/run_selftest.py`: 20 synthetic sample assertions pass with 0 errors, every export parses (TriG, N-Quads,
  JSON-LD), and 18 seeded faults each trigger the expected rule code.
- `python3 tests/score_output.py CASE_DIR OUTPUT_DIR`: structure, verbatim rate, scope coverage and RDF syntax of any
  nanopub-style result.json.
- Behaviour on missing, unreadable or malformed input: `docs/EXCEPTIONS.md`.

## Development checks

The kit was run on open-access papers supplied as paragraph JSON and as PDF, with English and Chinese instructions. In
finished runs every quote was found verbatim in the cited block with character offsets, and the N-Quads files had no
malformed lines. Run time and the number of assertions vary with the model and between runs of the same input.

## Limits

- The checks cover form, location, numbers and wording. Whether a quote entails a statement is the curator's decision.
- Heuristic warnings can miss or over-flag; candidates of W-ABSTRACT-ONLY must be read before they are linked.
- Table values need an explicit pass through the table layout blocks; a run that skips it extracts fewer of them.
- Figures are covered through captions and text only.
