# Validation and limits

## Checked by the scripts (deterministic, every edited sentence; `scripts/plcore.py`, `scripts/apply.py`)
- HARD gates: multiset of numbers with units, citation markers, figure/table/equation pointers, math spans and LaTeX
  commands; loss of a negation. A violating edit is reverted at `--final`.
- SOFT gates: hedge/booster balance, causal vs associative wording, quantifier classes, statistical terms. Reverted at
  `--final` unless declared (`TYPE: strength`, not accepted when the instruction forbids changing claim strength) or
  acknowledged (`ACK:`).
- Translation + polishing cases: only numbers, citation markers, pointers, math and LaTeX commands are gated.
- Whole-text sweeps: glossary variants left, spelling drift, abbreviation first use, lint hits before and after.

## Not checked
- Fluency and naturalness of the wording; whether an edit is the best one.
- Paraphrased hedges, causal or quantity wording outside `resources/lexicon.json`.
- Whether a suspected data error is one: it is flagged for the author, never corrected.

## Known failure modes
- False alarms: a SOFT finding may fire on a harmless rewording; answer it with an `ACK:` line.
- Under-editing: one pass leaves residual errors, so SKILL.md prescribes a read-back pass (`readback.md`). It is
  not enforced: `--final` runs without it.
- Glossary notes need a decision by the agent; only forbidden variants of non-conflicting rows are replaced by script.
- Sentence splitting can mis-split unusual abbreviations; merge ids (`S02+S03`).
- Long texts: work in batches and run `--final` in time; unedited sentences stay as they were.
- A fix in an older edits file does not override `edits_fix*.md`: precedence is by file name, not modification time.

## Self-test
`python3 tests/selftest.py` (28 known-answer checks, including the end-to-end synthetic example). `tests/make_case.py` writes a
synthetic case with known faults and `tests/score_polish.py` scores a polished result against its truth file.
