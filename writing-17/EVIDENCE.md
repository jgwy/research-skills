# Validation and limits

## What can be re-run

- `python3 scripts/mmtool.py demo DIR` runs `init` and `build` on the synthetic example; it must print
  `status=completed`, `errors 0`. Text outputs of that run are in `examples/synthetic/expected/`.
- Every build stores its checks (quotes, numbers, structure, relations, requirements, coverage) in `result.json`
  `checks` and prints them.

## What the build guarantees

- A `result.json` with every `output_contract` key exists from `init` on and is valid after every build.
- Seven editable formats and the previews are generated from one outline, so they cannot drift apart.
- Facts need a quote found in the material (exact, or fuzzy >= 0.88 and labelled so); multi-digit numbers in fact and
  summary labels must occur in a cited unit, otherwise the build is partial. Single digits are skipped. Derived numbers
  are only allowed in inference nodes; a missing formula is a warning.
- Causal edge types on observational designs, advice written as fact and unsupported relations are reported.

## Limits

- Development runs covered paragraph-addressed material, figure images and PDF-only input, with few draws each. Nothing is
  claimed about other models or other material shapes.
- Relation correctness is the weakest point: the checks verify evidence, not semantic direction. A human should read
  every edge against its quote.
- OCR can mix figure panels; panel values need a look at the figure.
- Long outlines written in one response can be cut off by a response cap; the three-file outline avoids this.
