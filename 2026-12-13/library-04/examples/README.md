# Minimal example (illustrative only, not a test case)

Input (invented): `/input/case.json` = `case.example.json`; `/input/files/` holds `analysis_notes_v1.md`,
`analysis_notes_v2.md` (adds an outlier rule), `slides_meeting.pdf` and its byte-identical copy
`slides_meeting - Copy.pdf`.

Run:
```
python3 scripts/lib_open.py --mode annotate
cat /app/work/lib/digest_2.md
python3 scripts/lib_find.py search "outlier rule"
# write /app/work/plan.json (see plan.example.json)
python3 scripts/lib_save.py
```
Illustrative result (example, abbreviated): `analysis_notes_v2.md` is the current version, `analysis_notes_v1.md` is
superseded; the copy `slides_meeting - Copy.pdf` is recorded as a
duplicate (identical sha256), not counted as
separate evidence; `/app/output` holds `result.json` (status `completed`), `REPORT.md`,
`manifest.csv`, `ops_log.csv`.

Annotate fields in the example plan: `annotation_edits` (meaning + tags per extracted mark A..), `notes` (kind, text,
source quotes, tags, links with basis) and answers that name the note and mark ids. All names and numbers in these
examples are invented.
