# research-proposal-planner (开题报告与研究计划书)

An agent skill for research proposals and study plans. The model writes the proposal in Markdown from the supplied
papers and the brief; scripts index the sources, check the draft and render the deliverables.

## Inputs
`case.json` (`task_instruction`, `output_contract`, optional organizer block) plus material files: material.json, PDF,
docx, md/txt notes, csv, and guide or work-order JSON files. Without a case.json, see `docs/USAGE.md`.

## Outputs
proposal.md, proposal.docx, proposal.pdf and preview PNGs, gantt.png/svg, evidence_map.json/csv, check_report.md/json,
run_manifest.json and result.json with every `output_contract` key.

## Run
An agent follows `SKILL.md`. By hand:

```bash
export RP_INPUT=/path/to/case_dir RP_WORK=/path/to/work RP_OUTPUT=/path/to/output
python3 scripts/prep.py $RP_INPUT/case.json   # index inputs, digest and audit pages
# write $RP_WORK/rp/draft.md (Markdown, unit ids in brackets)
python3 scripts/finish.py                     # check and render
```

Worked example with synthetic text: `examples/minimal/README.md`.

## Dependencies
Python 3.8+ standard library. Optional: pdftotext, LibreOffice, pdftoppm, matplotlib, pandoc. No network.

## Limits
The checks cover citations, numbers, structure and the brief's envelope, not the quality of the research idea. See
`EVIDENCE.md`.

## Reuse
Section titles, period, budget, people and length come from the brief, so other institutions' guides work unchanged.
`checklists/proposal_checklist.md` is usable without the scripts. Method and check codes: `docs/METHOD.md`; history:
`CHANGELOG.md`.
