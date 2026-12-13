# Validation and limits

## Re-runnable checks

- `bash tests/run_selftest.sh`: builds the synthetic two-paper example in a temporary directory and asserts the contract
  keys, the metric merge, the separation of the specimens and the executed queries.
- `python3 tests/score_run.py` on any case and output: contract completeness, cross-paper fusion edges, queries, and an
  independent re-check of every quote against its source paragraph.
- Behaviour on faulty input is listed in the README (exception handling).

## Development checks

The kit was run on pairs of open-access papers with paragraph JSON, including a pair that uses identical paragraph ids in
both papers. In finished runs all contract keys were filled, every query was executed or reported as no_result, no
cross-paper fusion edge was present and quotes were re-verified by the separate scorer. Run time and graph size vary with
the model and between runs of the same input.

## Limits

- Grounding (quote, number, source, merge type) is enforced by code; completeness is not. Result paragraphs without a
  citing node are listed as `UNCITED`.
- Whether an edge states the paper's claim correctly, and whether two terms mean the same thing, is the curator's decision.
- Figure pixels and supplements are not read.
