# faithful-rewrite: usage notes

What it does: rewrites the numbered, editor-flagged passages (E01...) of a scientific manuscript supplied as Word
(.docx), removing AI-style padding while preserving facts, research status, citations and claim strength, and
delivers drop-in replacements with a source-to-revision fidelity checklist.

## Files

| file | role |
|---|---|
| `SKILL.md` | the workflow the agent follows (trigger, steps, rewrite moves, protection points, output contract) |
| `scripts/extract_targets.py` | reads case JSON + Word (body, tables, highlights, native comments, footnotes, tracked insertions); writes `targets.json`, an `edits.json` template and a placeholder `result.json`; prints a brief |
| `scripts/build_result.py` | checks drafted replacements (numbers, citations, codes, status/hedge words, residual stock phrases, stronger-claim words, language, length) and writes `result.json`, `result.md`, `revised_manuscript.docx` |

Version: r4-1.0. Requirements: Python 3.8+ standard library; `python-docx` optional (revised .docx copy only;
skipped with a note when absent). No network access, no model-specific parameters.

## Steps

```sh
python3 scripts/extract_targets.py /input/case.json --work /app/work --out /app/output
# write /app/work/edits.json (one entry per target; schema in SKILL.md)
python3 scripts/build_result.py --work /app/work --out /app/output
```

A direct path works too: `python3 scripts/extract_targets.py manuscript.docx --work w --out o`.

## Limits and failure handling

- Targets are recognised by labels at the start of a paragraph (`[E01]`, `【E01】`, `E01:`) or by comments whose
  text starts with the ID. A target defined only by colour, with no ID anywhere, is not detected: the brief then
  reports "No numbered targets" and the result status is `unable_to_determine`.
- Highlight colour comes from run-level `w:highlight` or yellow shading; highlight inherited from a character
  style is not resolved.
- A missing or unreadable Word file leaves a placeholder result with `unable_to_determine` and the reason; nothing is
  reconstructed from the case description.
- SHA-256 of the Word file is compared with the case declaration; a mismatch is recorded in `uncertainties` and the
  supplied file is used.
- The automatic checks are lexical. They find dropped or added numbers/citations and lost status words; they do not
  judge meaning. The agent completes the semantic check (who observed what, what is planned, which citation supports
  which clause) and records it in the fidelity rows.
- The revised .docx replaces the text of numbered paragraphs only, keeps labels and comments, and removes the yellow
  highlight from replaced text. Character formatting inside a replaced paragraph collapses to the first run's style.

## Self-check and reuse

- After `build_result.py`, every target line should read `OK` or carry an explained `review_flag`.
- Status: `success` = every target has a replacement and no unexplained number/citation difference; `partial` =
  a listed gap; `unable_to_determine` = no usable manuscript.
- Reuse for other manuscripts: any genre or language; set author requirements in the Word requirement table or
  comments; any number of targets; `--out` redirects the deliverables.
- Run record: `result.json` → `run_record` links the input path and SHA-256, the skill version, the steps, the
  Python version and the docx-copy outcome to the delivered output. The organisers' public development manuscript
  (P01) was not included in the public download, so no P01 run record is bundled.
