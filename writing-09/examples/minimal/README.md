# Minimal example (EXAMPLE ONLY: invented data)

An English write-mode case on an invented engineering topic: twelve rooftop solar modules read before and after
cleaning (a paired design), with the dust removed from each module as a continuous predictor of the gain (a
regression). Inputs: module readings (`panels.csv`), a statistics printout (`stat_output.txt`, paired t-test and
least-squares fit), a summary table (`table1.md`), two figure captions (`figure_captions.md`) and field notes with
three invented references (`field_notes.md`). There is no draft: the section is written from the materials.

Two source problems are built in on purpose, and one design issue:
- Table 1 labels its ± values as SD, but they equal the standard errors computed from `panels.csv` (SD/sqrt(12));
- Table 1's header gives kW for values that are in watts;
- the before and after readings were taken on different days at different irradiance (in the field notes).
The kit computes the SD and SE from the raw data (digest), so the writer can see the mismatch; the example sections
report the computed SD, keep the table values as printed, and list all three items for the authors.

## Run it

```bash
S=/skills/weekly-skill/scripts            # or <skill dir>/scripts
E=/skills/weekly-skill/examples/minimal
python3 -B $S/rd_init.py --case $E/input/case.json --work /tmp/ex/work --out /tmp/ex/output
mkdir -p /tmp/ex/work/sections
cp $E/work/findings.json /tmp/ex/work/ && cp $E/work/sections/*.md /tmp/ex/work/sections/
python3 -B $S/rd_ledger.py   --work /tmp/ex/work
python3 -B $S/rd_check.py    --work /tmp/ex/work
python3 -B $S/rd_finalize.py --work /tmp/ex/work --out /tmp/ex/output
```

`work/` holds what the agent writes (findings with plain-string values and one computed percentage, sections with
[[anchors]]). Write mode needs no `changes.json`; in revise mode (a supplied draft) one entry per draft sentence is
required.

## What the audit reports (measured on this example, 2026-11-21)

| step | result |
|---|---|
| rd_check on `work/sections/` | 0 errors, 2 warnings (the SE-vs-SD sentence in Limitations, which is intended; the computed 9.6%, which the text labels as computed); 27/28 numbers traced, 1 derived |
| rd_finalize | status complete; 13 evidence-map claims; quotes 19/19 verified; three human-confirmation items (SE labelled SD, kW vs W, irradiance) |

## Illustrative output excerpt (EXAMPLE ONLY, case EX03-SYNTH, produced by the commands above on 2026-11-21)

`/tmp/ex/output/` then holds `results_discussion.md/.docx/.pdf`, `results_discussion_preview-1.png`,
`evidence_map.json/.md`, `change_log.md`, `verification_report.md` and `result.json`.

`results_discussion.md` (first paragraph; anchors removed):

> Every module delivered more power after cleaning than before (Figure 1). Mean output was 188.7 W before and 206.8 W
> after cleaning, a paired difference of 18.13 W (95% CI 14.34 to 21.91 W; paired t = 10.55, df = 11, p = 4.3e-07).
> Computed from the module readings, the standard deviation across modules was 13.798 W before and 11.36 W after
> cleaning; the ± values printed in Table 1 (4.0 and 3.3) correspond to standard errors, not standard deviations.

`result.json` (shape; long lists shortened here, full rows in the side files):

```json
{"case_id": "EX03-SYNTH",
 "deliverable": {"format": "Markdown (primary, editable) + DOCX + PDF/PNG preview", "files": ["results_discussion.md", "..."], "language": "en", "text": "## Results ..."},
 "preserved_facts": {"summary": "27/28 numbers traced to the materials, 1 computed, 0 untraced", "items": ["..."]},
 "evidence_map": {"file": "evidence_map.json (full rows with verbatim quotes) + evidence_map.md", "n_claims": 13, "items": ["..."]},
 "change_log": {"actions": ["..."], "human_confirmation": ["Table 1: the ± values (4.0, 3.3, 1.7) equal the standard errors ...", "Table 1 header says kW ...", "irradiance differed between the two reading days ..."], "unresolved": [], "file": "change_log.md"},
 "status": "complete", "uncertainty": ["..."], "material_gaps": ["..."]}
```
