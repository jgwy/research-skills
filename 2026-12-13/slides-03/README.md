# Academic template adaptation

Create a native PowerPoint from a venue deck and a scientific change order. The editable slide, its cells, page-level sources and exported view travel together.

## Running the main adapter

Use Python 3.10 or later with python-pptx, openpyxl and Pillow. The development installation used python-pptx 1.0.2 and openpyxl 3.1.5. A local LibreOffice executable exports the slides. Poppler supplies rendered glyph positions, previews and actual PDF font names. The adapter operates on local files.

1. Place the source files and a case.json with a case_id, instructions, input names and expected output fields in a directory.
2. Run `python3 scripts/adapt.py inspect --input INPUT`. Select a template and its actual layout indices. Read the paper and the approved measurements.
3. Follow the short JSON examples in SKILL.md. Use `python3 scripts/adapt.py build --input INPUT --plan PLAN.json --out OUTPUT`. Input paths in the plan are relative to INPUT or absolute. The original presentation stays in place.
4. Open the editable deck. In the chart, use Edit Data and open the Evidence worksheet for the value ranges, supplied locators and any calculation. Compare these with the PDF, slide notes and result.json.

## Scope

The adapter updates single native scatter, bar, column and line plots in place. It can fill an existing table and place an uncropped picture in a named frame or a region measured in slide inches. A text position can contain paragraphs, a quantitative slot can hold a chart or a table, and a picture is fitted in proportion. Duplicate layout names can be disambiguated by master or native part. Matching the layout is only one part of adaptation. Examine the rendered text, formula and qualification on every page. A change of projection software, font or master warrants another look. Mixed plots, linked error ranges, SmartArt, complex formulas and drawings may need a specialist editor. Do not flatten an existing editable chart or alter a locked slide to get a clean preview.

The alternate free-form manuscript workflow is documented in docs/NEW_DECK_WORKFLOW.md. Its commands and illustrative plain-text plans apply only to that workflow. It is separate from the JSON adapter. The source files in examples describe that alternate route.

For native numeric scatter plots in an existing chart or a new template slot, see [the XY guide](docs/XY_SCATTER.md). The numeric X/Y ranges and row-level evidence are retained in the embedded workbook.
