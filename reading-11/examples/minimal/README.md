# Minimal example (SYNTHETIC; the output is illustrative, NOT a formal case result)

Input: `input/case.json` + `input/material.json` (four invented paragraphs). `cards.json` is what the agent writes in step 2.

    SK=/skills/weekly-skill   # or the path of this skill folder
    python3 $SK/scripts/bk_prepare.py --input $SK/examples/minimal/input --work /tmp/ex/work --out /tmp/ex/out
    cp $SK/examples/minimal/cards.json /tmp/ex/work/cards.json
    python3 $SK/scripts/bk_build.py --work /tmp/ex/work --out /tmp/ex/out

Illustrative output (example only): `bk_build.py` prints `v0.1 ... status=answered`, one line per item such as
`[Q1] errors=0 warnings=0 | gold=2 no_citation=1 partial=1 wrong_number=0 false_refusal=0 empty=0 overlong=2 malformed=0`,
`baseline Q1 | answer: ..` lines for the real extractive-baseline run (auto scores hidden until reviewed), `rule agreement 34/34` and
`REVIEW`. Then write `/tmp/ex/work/review.json` (`{"Q1": {"score": 2, "reason": ".."}, ...}`) and re-run the build: it prints
the review next to each auto score and `DONE`, and records the agreement (e.g. 4/4) in result.json `result.real_run`; `/tmp/ex/out/benchmark/` then holds itemset.json, score_sheet.csv, runs/, failure_library.json,
dashboard.md, versions.json, manifest.json and a copy of bk_score.py. Edit one card and re-run: v0.2 is logged with
the changed item and the items whose scores stay comparable.

Score real answers: write `{"Q1": "92.4 ± 1.1 % [P003]", ...}` to answers.json and run
`python3 /tmp/ex/out/benchmark/bk_score.py --items /tmp/ex/out/benchmark/itemset.json --responses answers.json --out /tmp/ex/run1`.
