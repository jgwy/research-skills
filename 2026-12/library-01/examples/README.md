# Minimal example (illustrative only, not a test case)

Input (invented): `/input/case.json` = `case.example.json`; `/input/files/` holds `analysis_notes_v1.md`,
`analysis_notes_v2.md` (adds an outlier rule), `slides_meeting.pdf` and its byte-identical copy
`slides_meeting - Copy.pdf`.

Run:
```
python3 scripts/lib_open.py --mode organize
cat /app/work/lib/digest_2.md
python3 scripts/lib_find.py search "outlier rule"
# write /app/work/plan.json (see plan.example.json)
python3 scripts/lib_save.py
```
Illustrative output (example, abbreviated): `/app/output/library/PRJ-X/2024/notes/Doe_2024_AnalysisNotes_v2.md`,
`/app/output/library/PRJ-X/2024/notes/_versions/Doe_2024_AnalysisNotes_v1.md`; the copy `slides_meeting - Copy.pdf` is
recorded as a duplicate (identical sha256) and delivered once; `/app/output` also holds `archive/EXAMPLE-NOT-A-TEST-CASE_archive.zip`
with `archive_info.json`, `SHA256SUMS.txt`, `result.json` (status `completed`), `REPORT.md`, `manifest.csv`, `ops_log.csv`,
`replay.py`.
