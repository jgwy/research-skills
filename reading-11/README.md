# Reading benchmark kit (reading-benchmark-kit 1.7.1)

Builds judgeable literature-reading benchmark items from supplied text: item cards with verbatim evidence, machine-checkable
key facts and a 0/1/2 rule, a deterministic scorer, a synthetic checker, one real scored baseline run, a failure library
and versioned snapshots. The agent writes the cards; the scripts lint, score and version them.

## Inputs and outputs

- Input folder: `case.json` (instruction, workorder, `output_contract`) and material (JSON with ids and text, .txt/.md, or
  PDF through `pdftotext`).
- Output folder: `result.json`, `README.md` and `benchmark/` (itemset, scorer copy, score sheet, runs, failure library,
  dashboard, versions, manifest). The card format and all files are described in `docs/CARD_SPEC.md`.

## Run

```bash
python3 scripts/bk_prepare.py --input /input --work /app/work --out /app/output   # index, outline, card template
python3 scripts/bk_show.py X01-P012 --work /app/work                             # paragraphs verbatim; --grep REGEX
# write /app/work/cards.json (docs/CARD_SPEC.md)
python3 scripts/bk_build.py   --work /app/work --out /app/output                  # lint, check, score, snapshot
# write /app/work/review.json (0/1/2 per item) and run bk_build.py again to merge the review
python3 scripts/bk_score.py --items ITEMSET.json --responses answers.json --out DIR   # score any answers
python3 scripts/selftest.py
```

`SKILL.md` is the agent entry point; `examples/minimal/` is a synthetic case. `/skills/weekly-skill` in the commands is the
installed skill folder; use the path of this folder instead when it is installed elsewhere.

## Dependencies

Python 3 standard library; `pdftotext` (poppler) only for PDF material. No network, no model calls.

## Limits and reuse

Accept-string matching is lexical; references come from one reader and need a second reviewer before a version is frozen;
the extractive baseline only exercises the scorer (`docs/METHOD.md`). The scorer and card format work for any text with
paragraph ids; edit a card and rebuild to get a new version with the comparable items marked.
