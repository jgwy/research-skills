# Minimal example (EXAMPLE ONLY: invented material)

Input: `input/case.json`, `input/material.txt` (an invented paper-sheet bench), `input/artifacts/figure-workorder.json`.
Spec written by the agent: `figure.spec.md`.

Run it from the folder that holds `SKILL.md`:
```
export RF_INPUT=$PWD/examples/minimal/input RF_WORKDIR=/tmp/ex/work RF_WORK=/tmp/ex/work/rf RF_OUT=/tmp/ex/out
mkdir -p $RF_WORKDIR
python3 scripts/rf.py init
cp examples/minimal/figure.spec.md $RF_WORKDIR/
python3 scripts/rf.py build
python3 scripts/rf.py edit --reason "editability check" --op "DIAL.note=editability check"
```
Illustrative output (with matplotlib): `BUILD figure01: status=completed nodes=8 edges=7 stages=0 ...`, then figure01.svg /
.drawio / .dot / .png / .pdf / .spec.md, the content map, layout and report, `figure01_v2.*` with its edit record, and
result.json in /tmp/ex/out. The unstated mesh size is reported as a `missing` gap, and the support of the frame on the
mesh is drawn dashed as an inferred link.
