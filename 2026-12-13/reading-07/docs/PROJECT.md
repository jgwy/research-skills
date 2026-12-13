
# Source-grounded extraction cleanup

Open the case and its actual materials first. A literature-data handoff must use the **user's filenames, column names, physical observation identity and approved decision vocabulary**. Deliver the requested cleaned table and evidence ledger early. The following paths describe the installed kit; working files belong under /app/work and deliverables under /app/output.

1. Run `python3 /skills/weekly-skill/scripts/project.py inspect`. Read the case's exact output contract, source schema, authority records, input table and conversion dictionary. Identify whether an ID refers to a transcription, specimen, paper or physical source observation. Preserve raw text, original unit, location, context and IDs.
2. For tabular extraction plus an authority table, write a short JSON plan and run `python3 /skills/weekly-skill/scripts/project.py build --plan /app/work/projection.json`. This writes the actual full table, selected analysis subset, review report and case result in one invocation. Use the requested paths on the first save. Compare returned row counts to the input and read remaining contract keys. Finish any extra requirements in those actual files.

## Plan fields

- `data`: extraction CSV, TSV, JSONL, or a JSON array descriptor such as `{"file":"records.json","path":["records"]}`. A list joins tables using the same mapping. `reference` optionally points to an authoritative table in the same formats.
- `row`: map **id**, **key**, **value**, **unit** and optional **locale**, **property**, **source**, **locator** to actual input columns. The physical key can be a list of column names. `ref` maps **key**, **value**, optional **unit**, **property**, **source** and **locator** on the authority side. Reference and extraction keys can have different column names. If the reference puts a unit in the numeric expression, no separate ref unit is needed.
- `properties` maps each case-defined canonical property to `{"target":"...","rule":"...","transforms":{"unit spelling":[scale,offset]}}`. Scalar factors imply zero offset. Use case-supplied constants in preference to library defaults. A single response quantity can use `default_property`. Absolute values and interval endpoints take scale and offset; an uncertainty uses the magnitude of the scale only. Source/extraction agreement compares measurement kind and every applicable numeric component before any duplicate is selected.
- `locales`: declared input locale to decimal marker. `ref_decimal` describes the authority. `missing` lists source-documented missing tokens. `atol` and `rtol` set agreement tolerance to max(atol, rtol × absolute reference component). `select` accepts `lowest_id` or `first` for the agreeing physical observation representative.
- `columns`: ordered mapping of **requested output header** to semantic field: id, key, row_number, kind, value, low, high, uncertainty, rule, property, target, decision, canonical or note. `row.<original column>` and `ref.<original column>` preserve exact source fields. Omit unused fields. Do not populate a number that the source failed to report.
- `kinds` optionally maps point, pm, interval, lt, le, gt, ge and unknown to requested labels. `decisions` maps keep, duplicate, review_missing, review_unit, review_unparsed, review_identity and review_conflict. `fault_rules` maps missing, unit, unparsed, identity and conflict to the applicable case rule IDs. Preserve exact numeric, decision and codebook spellings.
- `files`: map **full**, optional **ready**, optional **review** and **result** to the requested paths. Full and ready respect CSV/TSV suffixes. `result_fields` can project existing status, artifacts, counts, sources, conversions, limitations and rows to other requested result keys. Add any additional substantive file or field the case requests.

For a single instrument export, a minimal plan might be:

```json
{"data":"readings.csv","row":{"id":"row","key":["report","probe"],"value":"reading","unit":"scale"},"default_property":{"target":"s","rule":"duration","transforms":{"ms":0.001}},"columns":{"original":"row.reading","source_id":"id","seconds":"value","decision":"decision"},"files":{"full":"durations.csv","result":"result.json"}}
```

For PDFs, multi-stage spreadsheets, per-method detection limits or bibliographic alias resolution that cannot be represented directly, use the [extended extraction and unit toolkit](EXTENDED_CLEANER.md) for the required operations. A custom short projection script is appropriate when the required layout differs. Write the final files and case-specific fields before adding optional diagnostics. Published generic filenames from the extended toolkit are intermediate products when the case names other deliverables.
