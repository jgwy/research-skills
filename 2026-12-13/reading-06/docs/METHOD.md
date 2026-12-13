# Method notes (repro-verify)

## Full workflow decisions

- **Numbers are referenced, not typed.** Comparisons point at `{run, key}`; the finalize script reads the value from
  the run record. Transcription errors between a log and a report are the commonest silent failure of hand-written
  reproduction reports.
- **Tolerance pre-registration.** `rv_run.py` copies `plan.json` to `plan.preregistered.json` (with timestamp and
  sha256) at the first run. finalize uses the frozen tolerance; a tolerance added or changed later is flagged
  `declared after the first run`. Priority of tolerance sources: case-given > paper > self-set with a stated reason.
- **Noise vs method difference.** Every run is repeated (default 2 reps) under a fixed environment
  (`PYTHONHASHSEED=0`, single-threaded BLAS/OpenMP). The max run-to-run difference per metric is recorded; a gap
  outside tolerance but within 3x that noise is reported as `outside_tolerance_but_within_run_noise`.
- **Attribution needs an experiment.** Confidence is assigned by rule, not by the agent: `confirmed` when an
  ablation run (a recorded text patch, env var or argument) moves the value beyond the tolerance band and brings
  it within tolerance, when a failed-run record shows an environment/data cause, or when two verified paper
  statements disagree (`paper_inconsistency`); `confirmed_partial` when the ablation (or a run-vs-run test)
  measurably moves the value without closing the gap; `likely` when the test shows no isolating effect or only
  quotes support it; `hypothesis` without verified evidence. Categories: parameter, implementation, environment, data, paper_underspecified,
  paper_inconsistency, randomness, numerical_precision, evaluation_protocol, unknown.
- **Parameter provenance.** Each parameter carries an origin class (paper_explicit, case_given, code_default,
  inferred_from_code, self_set, not_reported) and a verified quote or code line. Conflicts (text vs appendix vs code
  default) are recorded, not resolved silently.
- **Missing items are results.** The materials checklist marks original repositories, datasets (e.g. benchmark
  suites that need downloading), licences, versions, seeds and hardware as found / missing / needs_request.
- **Rule grade.** `reproduced` when each sourced claim has a matching eligible unmodified run; ablations and
  run-vs-run rows do not count toward the grade. Per-run verdicts show which candidate matches.

## Anchors

PDF: `file#p<page>.<block>` (PyMuPDF text blocks; pdftotext/pdfplumber paragraphs as fallback). Text, Markdown,
code, JSON: `file#L<line>`. Quote checks are whitespace- and case-insensitive and tolerate PDF hyphenation; a quote
found elsewhere in the same file repairs the anchor. Code evidence is checked within +-2 lines.

## Boundaries

This is a verification workflow for packaged candidates; it does not reconstruct authors' code, download data or
run physical experiments. It is not a benchmark harness: it compares a handful of key metrics with explicit
tolerances and explains the gaps.

## Revision 1.8.1 (2026-11-23)

- Chinese cases: the report's table headers, status line, check summary, confidence notes and missing-material lines
  are rendered in Chinese (JSON machine fields unchanged; English cases unchanged).

## Revision 1.8.3 (2026-12)

- Condition-scoped tolerances: when two tolerances read the same printed key with different paper values (one
  metric reported under two conditions), finalize requires each to name its candidates (`runs`). A named ablation no
  longer pulls the shipped run of the same script into its condition, so a run is judged only against the value
  reported for its own condition (no spurious outside-tolerance rows).
- Grade consistency: a self-grade below the rule grade `reproduced` is flagged; the agent either adds the failing
  comparison that justifies it or aligns grade, summary and contract text.
- The constant-factor patch warning no longer fires on exponentiation (`** 2`).
- Claim-level grade: a paper claim counts as reproduced when an as-shipped candidate of its condition lands within
  the pre-declared tolerance; candidates that miss are reported per candidate with their attributed causes instead of
  turning a reproduced claim into a partial grade.


## Revision 1.9.0 (2026-12)

The direct workflow preserves the requested data shape. A write-once protocol records the environment, settings and comparison rule before running. The candidate files remain intact. An independent calculation checks the published definition in the local setting. When no published value is comparable, the full workflow reports the number of agreeing pairs and leaves publication-level reproduction undetermined.

The full workflow reads explicitly typed fields before attaching optional tables. One common frozen absolute or relative tolerance can supply a scalar value. Multiple values or units require resolution at the metric level.
