# Minimal example (SYNTHETIC: invented text, not a test case, not a real result)

Input: `minimal/case.json`, `minimal/material.json`, `minimal/glossary.csv`. The edits file `minimal/edits_01.md`
illustrates what the agent writes after reading the batch file; it is an illustration of the format only.

```bash
SK=/skills/weekly-skill   # or the skill directory
python3 $SK/scripts/prepare.py --input $SK/examples/minimal --work /tmp/ex/pl --out /tmp/ex/out
cp $SK/examples/minimal/edits_01.md /tmp/ex/pl/
python3 $SK/scripts/apply.py --work /tmp/ex/pl --out /tmp/ex/out          # check: gates + verdict
python3 $SK/scripts/apply.py --final --work /tmp/ex/pl --out /tmp/ex/out  # outputs
```

Illustrative output (example only): `polished.md` with both paragraphs, `revision_record.md` with a 3-row table
(id | original | revised | type | reason | gate), `qa_report.json` with numbers 9/9, citations 3/3, pointers 1/1
preserved, and the lint count dropping because "a infrared", "tiles was" and "A lot of" were fixed.
