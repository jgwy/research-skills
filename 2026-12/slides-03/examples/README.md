# Minimal example (EXAMPLE ONLY, synthetic)

Input layout the tool expects (any names; roles are detected from case.json / material.json / workorder keys
and file names):

```
/input/case.json                       {"case_id": "EX-1", "task_instruction": "...", "output_contract": [...]}
/input/material.json                   optional list of materials
/input/paper.pdf                       the source paper
/input/artifacts/slide-workorder.json  {"mode": "create", "slide_count": 4, "duration_minutes": 5, "language": "en", ...}
/input/artifacts/target-template.pptx  the template (masters/layouts/theme)
/input/artifacts/starting-deck.pptx    only in adapt/edit mode
```

Call sequence:

```
python3 /skills/weekly-skill/scripts/ppt.py init     # profile + digests + figure list + skeleton result.json
# write /app/work/plan.md (see example_plan.md)
python3 /skills/weekly-skill/scripts/ppt.py build    # pptx + PDF + previews + checks + result.json
python3 /skills/weekly-skill/scripts/ppt.py finish   # only if build said the export is still running
python3 /skills/weekly-skill/scripts/ppt.py audit    # optional: print the inheritance audit
```

`example_plan.md` is an illustrative plan for a fictional paper; `example_result_excerpt.json` is an
excerpt of the result.json of that plan (invented paper, run without LibreOffice, hence status partial).
