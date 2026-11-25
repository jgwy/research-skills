# Examples (SYNTHETIC - not a test case, not a worked answer for any real paper)

`minimal/input/` is a fictional five-paragraph "mulch field trial" written for this skill (case_id
EXAMPLE-NOT-A-TEST-CASE). `minimal/assertions_sample.json` holds 20 sample assertions over it that pass every
check with 0 errors and 0 warnings; they illustrate the granularity rules:

| sample | illustrates |
|---|---|
| A1, A2, A7, A20 | method facts as `has_value` with value/unit qualifiers |
| A3 / A4 | one abstract sentence pair split into an effect and a null effect (`no_effect_on`, polarity negative) |
| A5, A14, A17 | hedged interpretation kept separate from the finding (modality hedged) |
| A9, A10, A11 | two measurements plus the comparison they support (`higher_than` + `qualifiers.measure`) |
| A13, A15, A16 | limitations stated by the authors (`not_detected_in`, `has_property`) |
| A18, A19 | claims of cited work: `claim_type` background, evidence `background_citation` |

Run it (writes to a temporary directory):

```bash
T=$(mktemp -d); mkdir -p $T/w/assertions; cp minimal/assertions_sample.json $T/w/assertions/batch1.json
python3 ../scripts/npkit.py --input minimal/input --work $T/w --out $T/o init
python3 ../scripts/npkit.py --input minimal/input --work $T/w --out $T/o build    # status=answered, 20 nanopubs
```
`../tests/faults.json` is the matching question set: 18 seeded faulty assertions, each with the rule code it must
trigger (`python3 ../tests/run_selftest.py`).
