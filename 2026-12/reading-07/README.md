# Literature data cleaning and standardisation

A rule-based cleaner for data records extracted from papers: field mapping, number locale, unit conversion with formulas,
name synonyms, duplicate / conflict / repeat decisions, source-page location, a change log and a review queue. Nothing
that needs scientific judgement is applied automatically.

## Inputs and outputs

- Input: `case.json` and the tables it names or that lie next to it (lists of records in JSON, CSV/TSV/JSON/JSONL/XLSX),
  plus optional papers (PDF, text) used to locate values.
- Output: `result.json`, `cleaned_table.csv`, `stats_table.csv`, `change_log.csv`, `review_queue.csv`, `duplicates.csv`,
  `unit_conversions.csv`, `field_mapping.json`, `report.md` (columns are described in `SKILL.md`).

## Run

```bash
python3 scripts/clean.py inspect --case case.json --work W --out O     # tables, proposed mapping, W/config.auto.json
# copy to W/config.json and add only what the case states (keys in SKILL.md)
python3 scripts/clean.py run     --case case.json --work W --out O
python3 scripts/check_output.py  --case case.json --out O              # must print RESULT PASS
```

`SKILL.md` is the agent entry point; `examples/` holds a synthetic case with its expected output. `/skills/weekly-skill` in
the commands is the installed skill folder; use the path of this folder instead when it is installed elsewhere.

## Dependencies

Python 3 standard library; `pdftotext` (poppler) is used for PDFs when present. No network.

## Limits and reuse

Values inside figures are not read; OCR-only PDFs locate poorly; synonyms beyond the seeds and paper-defined aliases need
an explicit rule; the bounds check is a heuristic flag. Units, synonyms, field names and rule texts are data in
`resources/*.json`; see `METHOD.md` for the rule order, the duplicate/conflict table and maintenance notes.
