# Validation and limits

## What can be re-run
- `sh tests/selftest.sh` builds a tiny synthetic project with planted faults and checks that `srcdump.py`,
  `texbuild.py` and `texaudit.py` report them.
- `bench/`: two synthetic cases. `python3 bench/score.py CASE_DIR OUTPUT_DIR` rebuilds the project an agent delivered
  and prints automatic metrics: build status, undefined references and citations, duplicate labels, BibTeX problems,
  audit findings, contract keys of `result.json` and, for B1-repair, which planted faults were fixed or flagged.
  B1-repair holds eight planted faults listed in `expected.json`. The metrics do not measure writing quality.
- Every run leaves `build/build_report.json`, `build/audit.json` and `BUILD.md`, so a build can be replayed.

## Limits
- Superscripts in PDF text extraction can be displaced; equations from PDFs need a manual re-read (rule in SKILL.md).
- Wall time on long Chinese write-ups depends on the speed of the model; the provisional `result.json` rule limits the
  damage of an interrupted run.
- The number audit compares tokens and cannot judge whether a derived value is correct.
