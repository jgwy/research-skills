# Minimal example (synthetic; illustrative output only, not an official test case)

```bash
export SL_WORK=/tmp/sl_ex SL_OUT=/tmp/sl_ex_out
python3 ../../scripts/prepare.py case.json
cp review_example.md /tmp/sl_ex/review_01.md
python3 ../../scripts/build.py --final        # expect CLEAN, then read /tmp/sl_ex_out/structure_review.md
```
