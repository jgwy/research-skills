# Illustrative output (EXAMPLE ONLY, not a real run)

Copy `manuscript.tex.txt` to `manuscript.tex` (bundles may ship only plain-text extensions), then: `FMT_INPUT=examples/minimal/case.json FMT_OUT=/tmp/o FMT_WORK=/tmp/w python3 scripts/fmtkit.py intake`, then
`build`, then `finalize`.

Expected shape of the build checklist (values illustrative):

```
[pass] paper        req=B5   | got=176.0 x 250.0 mm
[pass] margin_left_mm req=21 | got=21.0
[pass] line_spacing req=1.35 | got=baseline pitch / size within tolerance of 1.35 x 1.2
[pass] table_caption req=below | got=1/1 tables OK   (caption moved below the tabular)
[pass] ref_author_limit req=4 | got=0 entries exceed the limit   (Ilves K, Marr T, Sato H, Nunez P, et al)
[pass] content_fidelity | word ratio 1.0000, 0 text edits, numbers missing 0
```

`result.json` keys: case_id, deliverable (title of the formatted manuscript, delivered files, spec_conformance
lines "item: required X [source] -> measured Y: pass", content_fidelity, open_items, build, checklist_summary,
formatted_source), preserved_facts
(unit counts, diffs, numbers), evidence_map (spec item -> source -> measured), change_log (changes, conflicts,
human_checks, gaps), status.
