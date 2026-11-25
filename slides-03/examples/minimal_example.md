# Minimal example (illustrative only)

Input (synthetic): `/input/case.json`
```json
{"case_id": "EXAMPLE-ONLY", "task_instruction": "Make a 5-minute, 5-slide group-meeting talk from /input/paper.pdf on the template.",
 "output_contract": ["case_id", "status", "editable_source", "export_artifact", "content_map", "compliance_checks", "exceptions"]}
```
plus `/input/paper.pdf` and `/input/artifacts/target-template.pptx`.

Calls:
```
python3 /skills/weekly-skill/scripts/inspect_case.py
# read /app/work/src/S1.digest1.md and digest2.md, sed -n the result pages
# write /app/work/plan.json and /app/work/qa.json
python3 /skills/weekly-skill/scripts/check_plan.py
python3 /skills/weekly-skill/scripts/build_deck.py && python3 /skills/weekly-skill/scripts/finalize.py
python3 /skills/weekly-skill/scripts/render_check.py && python3 /skills/weekly-skill/scripts/finalize.py
```

Illustrative plan slide (example values):
```json
{"no": 3, "role": "result", "title": "The new catalyst doubles yield at room temperature",
 "bullets": ["Yield 42% vs 21% (control), 25 °C", "Three repeats, same batch"],
 "figure": {"ref": "Figure 8", "source": "S1", "page": 6, "caption": "Yield vs temperature"},
 "evidence": [{"source": "S1", "loc": "p.6, Results", "quote": "the yield increased from 21% to 42% at 25 °C"}],
 "strength": "moderate", "notes": "Read the left panel first ... Only one batch was tested, so treat this as moderate.",
 "seconds": 70}
```

Illustrative result.json excerpt (example):
```json
{"case_id": "EXAMPLE-ONLY", "status": "complete",
 "editable_source": {"path": "/app/output/presentation.pptx", "slides": 5, "template_base": "/input/artifacts/target-template.pptx"},
 "export_artifact": {"pdf": "/app/output/presentation.pdf", "previews": ["/app/output/previews/slide-01.png"]},
 "content_map": [{"slide": 3, "claim": "...", "evidence": [{"quote": "...", "verified_in_source": true, "verified_page": 6}], "evidence_strength": "moderate"}],
 "compliance_checks": [{"check": "pdf_page_count", "result": "pass"}],
 "exceptions": []}
```
