# Minimal example (EXAMPLE ONLY: invented material)

Input: `input/case.json`, `input/material.txt` (invented four-sentence pathway), `input/artifacts/figure-workorder.json`.
Spec written by the agent: `figure.spec.md`. Build output: `build_output.txt`.

Run it:
```
cd examples/minimal
export FIG_INPUT=$PWD/input FIG_WORK=/tmp/ex/fig FIG_OUT=/tmp/ex/out FIG_SPEC=$PWD/figure.spec.md
python3 ../../scripts/figtool.py init
python3 ../../scripts/figtool.py build
```
Produces in /tmp/ex/out: figure.svg (v1), figure_v2.svg (SLY1 relabelled; 8 other elements byte-identical),
figure.pdf / figure.png (89 mm, 600 dpi, fonts embedded), content_map.csv, edit_record.json, figure_report.md,
result.json (status completed; the unsourced SLY1 compartment is reported as a `missing` exception).

What it shows: inhibition drawn as T-bars (MPK9 -| SLY1, SLY1 -| ROOTIN), binding as a plain line, compartments as
bands, an inferred placement marked `basis=I` with a note and a gap instead of a fake citation.
