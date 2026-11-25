# graphical-abstract-builder: maintainer notes

## Why it exists
A base agent asked for a graphical abstract usually writes an ad-hoc matplotlib script per case: the layout changes
run to run, numbers are typed by hand with no link back to the source, text overflows silently, the deliverable is
a PNG (or an SVG made of outlined paths), and a later correction means redrawing. This skill separates the
scientific decisions (a small JSON spec written by the agent, every element carrying its source) from a
deterministic renderer and checker.

## Method
1. `extract_sources.py`: every input file -> text with page markers (pdftotext / PyMuPDF / pdfplumber / pypdf,
   stdlib DOCX/PPTX/XLSX, tesseract for images when present).
2. Spec: panels in reading order question -> method -> result -> conclusion; entities typed by kind; relations
   typed from a closed vocabulary (causal vs association are drawn differently); data series copied from tables.
3. `ga_build.py`: fixed grid layout (panels, flow chevrons, legend band, footer); text wrapped and shrunk to fit with
   a 7 pt floor at the export dpi; Okabe-Ito palette; values printed on bars (colour is never the only channel);
   bars start at zero unless declared. One primitive list renders to SVG (layered, ids, data-source attributes),
   to matplotlib (PNG + PDF with TrueType fonts embedded) and, without matplotlib, to a stdlib vector PDF.
4. Checks measured on the render: text bounding boxes vs their boxes, overlaps, canvas bounds, min font in pt,
   PDF font embedding (pdffonts), PNG size, ink per panel and at the margin (PIL), grey-level distance of group
   colours, legend completeness, then `ga_trace.py` locates every on-figure number / label / quote in the sources.
   One automatic repair pass re-wraps with a wider width estimate if an overflow is measured.
5. `ga_edit.py`: JSON ops on the spec -> new tagged version beside the old one, element-level SVG diff, edit log.
6. `ga_result.py`: result.json with all output_contract fields; unknown fields from `spec.result_fields`.

## Minimal example (EXAMPLE output, invented study)
Input: `/input/case.json` (case_id, output_contract), `/input/paper.pdf`, `/input/artifacts/figure-workorder.json`,
`/input/data/rates.csv`. Spec: `templates/spec_example.json`.
```
python3 scripts/ga_result.py --init
python3 scripts/extract_sources.py
python3 scripts/ga_build.py --spec templates/spec_example.json
# BUILT graphical_abstract.svg  2126x1063 px @300 dpi  renderer=matplotlib ...  checks: ...
#   (run without real sources, the example FAILs numbers_traced_to_source: by design nothing is invented)
```
Outputs in /app/output: graphical_abstract.{svg,png,pdf}, build_report.json, caption.md, ga_spec.json, result.json.

## Dependencies
Required: Python 3.8+. Optional (auto-detected): matplotlib (render + measured checks), PIL (pixel checks),
pdftotext/pdffonts (poppler), PyMuPDF/pdfplumber/pypdf, cairosvg/rsvg-convert/inkscape/ImageMagick, pdftoppm/gs,
tesseract. No network.

## Reuse
The spec format, layer names and legend vocabulary are stable; `templates/spec_example.json` is a starting
template. Layer order: background, panels, relations, entities, data, text, legend, footer.

Version 1.4.0 (2026-11). Limits: see SKILL.md.

## Changes in 1.4.0
- Workorder requirement coverage: every required element / panel named in the workorder JSON is matched to the
  spec's `requirements` list (ids it cites are resolved); open items are a WARN; the table goes into result.json as
  `workorder_requirements`, so a reviewer can check item by item what is on the figure and what was left off and why.
- `four_elements_present` check: question, method, results and conclusion panels all present.
- SKILL.md: a named causal chain is drawn whole inside one panel (relations never cross panels).

## Changes in 1.3.0
- `highlights`: key-number cards for a conclusion (or any text-only) panel; values traced, computed ones checked
  through their `derived_from` operands (an unverifiable derivation counts as an untraced number).
- Text-only panels set statement, highlights and bullets as one block instead of leaving a gap in the middle.
- Every `text_fit` FAIL states how many characters fit, so one edit fixes it.
- Elbow arrows between non-neighbouring entities get a reserved gutter, so their heads stay inside the panel.
- Pixel canvases (width_px/height_px) are judged at native pixel size for the minimum font (11 px).

## Changes in 1.2.0
- No text is ever cut with "..." on the figure: every truncation (title, heading, bullet, entity note, relation
  label, chart title/note/category, footer) is a FAIL that names the element, so the agent shortens it and moves
  detail to the caption. SKILL.md gives a word budget per element.
- Line charts over numeric x use a true numeric scale; close end labels are pushed apart.
- Chart panels are wider than text panels (weights 1.25 vs 1.0, `width_weight` overrides).
- Rendered text gets typographic symbols (+/- to plus-minus, -> to arrow, mm3 to mm with superscript 3, 10^6);
  the spec keeps the author's text, so source tracing is unaffected.
- `proposed` relation type (dashed arrow) for hypothesised links.
- Chart tick, axis and value fonts never drop below the 7 pt print floor; wrapping breaks after hyphens.
- Step 4 always produces a source-preserving v2 (the task requires one).
- Non-adjacent relations in one entity column are routed through the left gutter (never across the entity between).
- `value_format` accepts "{:.1f}", ".1f" and "%.1f" (a bare format spec used to print literally on the bars).
- Vertical bars whose labels cannot fit become horizontal bars; horizontal-bar axis labels stay inside the chart.
- Long words are not split mid-word while a smaller icon or font would avoid it.
