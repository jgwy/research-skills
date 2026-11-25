# evidence-mindmap (思维导图生成)

An agent skill that turns papers, reviews, experiment or project plans and meeting notes into an editable mind map. The
model writes one outline; scripts verify every quote and number against the material, check structure and relations, and
render all formats.

## Inputs
`case.json` (task, `output_contract`) plus material: material.json with paragraph ids, PDF, docx, md/txt, csv/tsv, images
(OCR). `.doc/.pptx/.xlsx` via LibreOffice conversion.

## Outputs
`mindmap.xmind/.mm/.opml/.md/.mmd/.dot/.drawio` (editable), `.svg/.png/.pdf` previews, `evidence_map.csv`,
`mindmap.json`, `mindmap_report.md/.docx`, the outline itself and `result.json`. Details: `docs/USAGE.md`.

## Run
An agent follows `SKILL.md`. By hand:

```bash
python3 scripts/mmtool.py init --case case.json --work WORK --out OUT
# write WORK/map.outline.md (grammar: docs/OUTLINE_FORMAT.md, starting points: templates/)
python3 scripts/mmtool.py build --work WORK --out OUT
python3 scripts/mmtool.py demo DIR     # synthetic example, also the regression check
```

## Dependencies
Python 3.8+ standard library for the core. Optional: poppler/PyMuPDF/pypdf (PDF text), matplotlib, rsvg-convert, cairosvg,
inkscape, Chromium, LibreOffice or graphviz (PNG/PDF), python-docx (report), tesseract (OCR). No network.

## Limits
The scripts check evidence, not importance or the reading of a relation; see `EVIDENCE.md` and the Limits section of
`docs/USAGE.md`.

## Reuse
New relation types and modes: Maintenance section of `docs/USAGE.md`. Method and role definitions: `docs/METHOD.md`.
