# Validation and limits

## What can be re-run
- `bash tests/run_selftest.sh`: the bundled synthetic example builds with `status=complete errors=0`, and a copy with
  seven seeded faults (paraphrased quote, wrong anchor block, causal wording on a grade-C claim, generalisation from
  one source, changed number, flipped sign, untagged invented fact) must produce the matching checker messages.
- `evidence_kit.py check` on any case re-checks quotes, block ids, numbers, wording against grade and claim tags;
  `build` does the same and evaluates the constraints. `verification_report.md` holds the re-run command.

## What the checks do
- Quotes: each quote must be found in the block it cites after normalising case, whitespace, dashes and quote marks
  (exact), or after also removing punctuation (INFO). Anything else, an unknown block id, or a
  supported/partial/conflicting claim without evidence is an ERROR.
- Numbers in claims: each must be found in the cited blocks. Exempt: integers 0-10, and claims marked not_found or
  not_supported. A claim with a `derivation` (or role `derived`) is accepted without recomputing the formula.
- Numbers in tagged manuscript sentences: each must be found in the tagged claims, their quotes, cited blocks or
  derivations, or in `sources_meta`. Integers 0-10 are exempt unless written as a sample size (n = 5, 5 samples).
  An untagged sentence that contains a checked number is an ERROR, one with only finding or causal words a WARN; very
  short untagged sentences are skipped.
- Wording: lexicon lookups on claims and sentences (strong or causal words on grades C/D, generalising words resting
  on one source, gaps cited as fact).
- `status` is `complete` only with a draft, 0 ERRORs and no constraint FAIL; constraints without a machine check are
  reported as self-reported and do not block it.
- Source anomalies (impossible p, negative chi-square, t/p disagreement, correlation outside [-1, 1]) are found by
  patterns in running text; a hit is a prompt to look, and no hit proves nothing.

## What they do not do
- Support verdicts and strength grades are the writer's judgement; the scripts test some consistency rules, not truth.
- The set of claims, the appraisal of the sources and the quality of the prose depend on the writer.
- Numbers are matched as values: an equal number with another meaning in the same block passes.
- Other limits (lexicon heuristics, PDF tables, scanned PDFs, reference metadata): `docs/METHOD.md`.
