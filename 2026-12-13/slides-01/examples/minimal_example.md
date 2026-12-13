# Minimal example (ILLUSTRATIVE ONLY: fictional paper, not a formal case result)

Input (fictional): `/input/case.json`

```json
{"case_id": "EXAMPLE-1",
 "task_instruction": "Make a 6-slide, 8-minute group-meeting talk from paper.pdf using artifacts/template.pptx; notes required.",
 "output_contract": ["case_id", "status", "editable_source", "export_artifact", "content_map", "compliance_checks", "exceptions"]}
```

Calls

```bash
S=/skills/weekly-skill/scripts
python3 $S/inspect_case.py /input/case.json         # inventory, digest, skeleton result.json
sed -n 1,70p /app/work/paper/digest.md               # read the digest (and the rest)
# write /app/work/plan.json (below)
python3 $S/build_deck.py /app/work/plan.json
python3 $S/check_deck.py --plan /app/work/plan.json  # PDF + PNG export and checks; fix FAILs, rebuild
python3 $S/audit_claims.py                           # each statement beside its closest paper sentence; fix
python3 $S/finalize.py                               # records + result.json
```

Plan (fictional numbers, for the format only)

```json
{"template": "/input/artifacts/template.pptx", "target_slides": 6, "min_font_pt": 18,
 "audience": "group meeting", "duration_min": 8, "language": "en",
 "storyline": ["Catalyst X degrades within hours", "Cause: surface oxidation", "Idea: thin oxide shell",
               "Shell keeps 90% activity after 100 h (Fig. 8)", "Works for two other metals (Table 5)",
               "Limit: tested only at 25 C"],
 "coverage": {"C2": 3},
 "slides": [
  {"role": "title", "title": "A thin oxide shell keeps catalyst X active", "subtitle": "A. Author et al., J. Example 2099\nGroup meeting",
   "notes": "Thirty-second framing: the paper claims a coating that stops the activity loss that limits catalyst X. I will show the cause, the coating, the 100-hour test and where the claim stops.", "sources": ["p.1"]},
  {"role": "motivation", "title": "Catalyst X loses activity within hours", "bullets": ["Activity halves in the first hours of operation", "Surface oxidation is the suspected cause"],
   "sources": ["Sec. 1 (p.1)"], "notes": "Start from the practical problem ... (40-80 words, adds context not on the slide)"},
  {"role": "result", "title": "The shell keeps 90% activity after 100 h", "bullets": ["Uncoated: activity lost within the test", "Coated: 90% retained at 100 h"],
   "figure": {"path": "/app/work/paper/figs/fig_8.png", "label": "Fig. 8", "page": 31, "caption": "Activity versus time, coated vs uncoated"},
   "sources": ["Fig. 8 (p.31)", "Sec. 6.5 (p.31)"], "notes": "Point at the two curves ... likely question: what temperature? Answer: 25 C only (Sec. 5, p.27)."}
 ],
 "exceptions": [], "uncertainty": ["Long-term data beyond 100 h not reported in the paper"], "changes": ["Merged two sections into the result slide (slide limit)"]}
```

Output files (in `/app/output/`): `presentation.pptx` (editable, template layouts, notes pages), `presentation.pdf`,
`preview/slide-1.png ...`, `evidence_map.json/.csv`, `outline.md`, `speaker_notes.md`, `render_record.json`,
`change_log.md`, `result.json`. Example `result.json` excerpt (illustrative):

```json
{"case_id": "EXAMPLE-1", "status": "completed",
 "editable_source": {"path": "/app/output/presentation.pptx", "slide_count": 6, "slides": [{"slide": 3, "claim": "The shell keeps 90% activity after 100 h", "figures_tables": ["Fig. 8"], "sources": ["Fig. 8 (p.31)"]}]},
 "content_map": {"per_slide": [{"slide": 3, "sources": ["Fig. 8 (p.31)", "Sec. 6.5 (p.31)"], "numbers_not_verbatim_in_paper": []}]},
 "export_artifact": {"pdf": "/app/output/presentation.pdf", "pdf_pages": 6, "fonts": {"substitutions": []}},
 "compliance_checks": {"fails": [], "warns": []},
 "exceptions": {"exceptions": ["none"], "uncertainty": ["Long-term data beyond 100 h not reported in the paper"]}}
```
