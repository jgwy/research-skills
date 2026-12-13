# slidekit 1.0.0: template-bound academic slides with evidence mapping

A reusable Skill that turns a paper (PDF/DOCX/MD/JSON material) plus a slide work order, a target `.pptx` template
and, when given, a starting deck into a native, editable academic presentation, together with the records a
reviewer needs to check it: per-slide claim-source map, speaker notes, PDF export with previews, render checks,
versions and change log.

## Revision of an existing presentation

For targeted updates use the **inspect and revise** path in SKILL.md. It applies multiple operations across slides from one JSON plan, including native category and XY measurements, identity-matched tables, captions and speaker notes. The same plan can reorder original pages, remove obsolete slides, insert new native plots or tables and keep named source pages intact. The slide history records original and final positions. The category editor records both the original and revised physical scales. For linear clustered columns with an explicit zero baseline, visible grid ticks and distinct RGB fills it compares projected vector heights against the stored data. Supply delivery names in the plan. See docs/scatter-revision.md for the numeric scatter interface. A deliberate rewrite of the talk uses the new-deck procedure in docs/full-deck.md.

## What it adds over a plain agent

| failure of a plain agent (task statement) | what slidekit does instead | where it is checked |
|---|---|---|
| paragraphs pasted into text boxes | plan with claim titles, <= N bullets, notes carry the detail; text-fit estimate per box shrinks within the template's size hierarchy down to a floor, else flags the slide | `text_fit_and_density`, `render_text_inside_shapes` |
| numbers copied wrong or rounded | every number on titles, bullets, tables and charts is searched in the source text | `numbers_traceable` |
| invented evidence | every content slide carries `loc` + verbatim quote; quotes are matched (normalised) against the extracted text | `quotes_verbatim_in_source`, `claim_source_map.csv` |
| placeholder or invented plots | native tables/charts only from printed numbers; original figures cropped from the PDF by caption; bitmap-only data are never re-plotted | `visuals_inserted`, `figure_bitmap_no_data` exception |
| template fonts/colours/footer overwritten | slides are added on the template's own layouts; fonts/colours inherited from the theme; footer and slide-number placeholders cloned from the layout; master/layout/theme parts hash-compared | `template_master_layouts_theme_unchanged`, `fonts_inherit_template` |
| editing one slide breaks others | edit mode leaves the other slides untouched (canonical XML hash) and edits text in place, preserving run formatting | `preserved_slides_identical` |
| export collapses (fonts, overflow, cropping) | LibreOffice export; per page: page count, title present, words outside the page, words outside their shape boxes; PDF fonts vs template fonts | `render_*`, `export_page_count` |
| no way back to an earlier version | every build saved as `versions/presentation_vN.pptx` + `plan_vN.json`; `CHANGELOG.md` with per-slide diff | `CHANGELOG.md` |

## Inputs

Read at runtime from `/input`: `case.json` (case_id, output_contract), `material.json` and paper files,
`artifacts/slide-workorder.json` (mode, total slides, audience, duration, language, rules), `target-template.pptx`,
and for edit/adapt a `starting-deck.pptx`. File roles are found by name and by the work order's keys; nothing is
assumed from labels.

## Usage

```bash
S=/skills/weekly-skill/scripts
python3 $S/deck.py intake                 # inventory, template/deck inspection, source text, placeholder result.json
python3 $S/deck.py text --pages 1-3       # read the source with locators   (--layout for tables)
python3 $S/deck.py find "64\.\d" "Table 8"
# write /app/work/plan.json (schema in docs/full-deck.md; example: examples/minimal/plan.example.json)
python3 $S/deck.py build                  # pptx + checks + PDF/PNG + result.json + records
python3 $S/deck.py finalize               # only if the PDF export was still running
python3 $S/deck.py check                  # final check list
python3 $S/deck.py doctor                 # available tools
```

Local use: set `DECK_IN`, `DECK_WORK`, `DECK_OUT` to your own folders.

Minimal example (illustrative only, not a formal case): `examples/minimal/case.json`,
`examples/minimal/slide-workorder.json` and `examples/minimal/plan.example.json` show the interface; with a
5-page PDF and any template, the commands above produce `presentation.pptx` (5 slides), `presentation.pdf`,
`previews/slide-1..5.png`, `result.json`.

## Method

1. **Intake**: OOXML read with the standard library (slide size, theme fonts/colours, master decoration,
   layouts and placeholders, starting-deck slides with text/notes/pictures and per-slide canonical hashes); PDF text
   per page (pdftotext, PyMuPDF, pdfplumber in that order), captions, raster/vector graphics per page.
2. **Plan** (by the agent, per SKILL.md): storyline (question, approach, key results, limitations, take-home), one
   narrative role per slide, claim titles, bullets, one visual, notes, seconds, sources.
3. **Slot filling**: layout chosen from role + content (title / section / title+content / two-content /
   title-only); bullets go into the body placeholder, visuals into the second content slot or a computed split;
   unused empty placeholders removed; footer/slide number cloned from the layout; notes into the notes page.
4. **Visuals**: native tables (column widths by content), native charts (column/bar/line/pie/stacked/scatter,
   data labels with the exact values, theme colours), figure crops from the PDF located by caption (raster image
   above/below, else union of vector paths, else text-gap guess, reported).
5. **Checks** at build time and render time (see table), written to `result.json.compliance_checks` and
   `check_report.json`; status `complete` only when the PDF exists and no check failed.

## Dependencies

Python >= 3.8. `python-pptx` (any 0.6.x/1.0.x) and `lxml` for the main builder. Nothing is installed at run time:
without them `deck.py build` switches to a stdlib OOXML builder (`scripts/fallback.py`, zipfile + string surgery
on the template/deck XML) that supports generate, adapt and edit (kept slides untouched, in-place text edits keeping
run formatting, new slides on the package's layouts, delete/reorder, native tables, pictures, source lines, notes
when the package has a notes master). Degradations (charts as native tables, notes in `speaker_notes.md` when no
notes master exists) are reported in `exceptions`. Optional: PyMuPDF (figure crops by caption; poppler fallback), Pillow (image size; stdlib
PNG/JPEG reader fallback). Export: LibreOffice `soffice` (headless); previews: poppler `pdftoppm`; fonts:
`pdffonts`. Missing tools are detected and reported (`deck.py doctor`).

## Limits and known issues

- Text fit is estimated from character widths (CJK = 1 em, Latin ~0.5 em); the render check catches remaining
  spill-over by comparing PDF word boxes with shape boxes (tolerance 9 pt).
- Figure crops by caption can include neighbouring labels or miss a panel; the crop method and box are recorded
  per slide (`content_map[].visuals[].method`), previews show the result.
- Charts are redrawn only from numbers printed in the material; values read off a bitmap are out of scope.
- A template without a title+body layout gets text boxes; a template font missing on the rendering machine is
  substituted in the PDF only (reported as `font_missing_in_renderer`); the PPTX keeps the template font.
- Slide count, audience and language come from the work order; when absent, the agent states its choice in
  `uncertainty`.
- Not in scope: paper reading for literature reviews, new data visualisation algorithms, prose polishing.
