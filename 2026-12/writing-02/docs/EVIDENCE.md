# Validation and limits

## What can be re-run
- `sh tests/selftest.sh` builds a tiny synthetic project with planted faults and checks that `srcdump.py`,
  `texbuild.py` and `texaudit.py` report them.
- `bench/`: two synthetic cases. `python3 bench/score.py CASE_DIR OUTPUT_DIR` rebuilds the project an agent delivered
  and prints automatic metrics: build status, undefined references and citations, duplicate labels, BibTeX problems,
  audit findings, contract keys of `result.json` and, for B1-repair, which planted faults were fixed or flagged.
  B1-repair holds eight planted faults listed in `expected.json`. The metrics do not measure writing quality.
- Every run leaves `build/build_report.json`, `build/audit.json` and `BUILD.md`, so a build can be replayed.

## Paired runs with and without the Skill (December 2026, replica of the official harness)
Same case input, same harness (DeepSeek Harness 0.1.1-rc.2, DeepSeek V4.1 Flash, 64 requests / 900 s /
16k tokens per reply), TeX Live 2023. Four private development cases of different shapes (not shipped), every output
scored blind against the task rubric's effect items (completion 15, correctness 15, completeness 5,
verifiability 5 = 40). Mean of the draws; a run without `result.json` scores 0.

| case shape | no Skill | this Skill | notes |
|---|---|---|---|
| repair a broken multi-file English project + data file | 0 / 0 (no `result.json`: request cap, timeout) | 37 (n=1, same repair rules); 30 / 37 with an earlier revision that lacked the data-file rule | Skill runs 226-335 s, 13-17 requests |
| migrate a Markdown draft into a journal class with required fields | 35 / 0 (second draw timed out) | 35-36 (n=4; this version and two earlier revisions with the same mode table) | the mode table stops "rewrite from the material" |
| English methods section from structured material + image | 27-32.5 | 22-32.5 | no measured gain; equation reconstruction traps remain |
| Chinese two-section write-up from an English PDF | 0 / 22 | 20 / 29 | no-Skill draw 1 used all 64 requests without a result |

What changed in this version and why (each fix answers a defect seen in the runs above): a mode table (write /
repair / migrate; migration keeps the draft's text), a missing `\ref` target becomes a visible `[missing: ...]`
marker instead of a re-anchored label, a value that disagrees with a data file is flagged and never overwritten,
incomplete `.bib` entries are marked by a comment (a `note` field is printed in the reference list), a list of
typical silent conflicts, and no `read_image` calls (the model cannot view images).

## Limits
- Superscripts in PDF text extraction can be displaced; equations from PDFs need a manual re-read (rule in SKILL.md).
- Wall time on long Chinese write-ups depends on the speed of the model; the provisional `result.json` rule limits the
  damage of an interrupted run.
- The number audit compares tokens and cannot judge whether a derived value is correct.
- Write-mode quality varies a lot between draws of the same model on the same case (20-33 of 40 observed);
  repair and migration benefit most from the Skill.
