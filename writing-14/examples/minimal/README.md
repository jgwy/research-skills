# Minimal example (SYNTHETIC: not a test case, not a real study)

`input/` holds a made-up brief and a made-up two-paragraph note about plant watering; `draft.md` is a proposal an
agent might write. Run:

```bash
cd examples/minimal
RP_INPUT=$PWD/input RP_WORK=/tmp/rp-ex/work RP_OUTPUT=/tmp/rp-ex/output python3 ../../scripts/prep.py input/case.json
RP_INPUT=$PWD/input RP_WORK=/tmp/rp-ex/work RP_OUTPUT=/tmp/rp-ex/output python3 ../../scripts/finish.py draft.md
```
Expected: `FINISH 1: status=complete errors=0 ...` and proposal.md/.docx, gantt, evidence map, result.json in the output dir.
