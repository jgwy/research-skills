# academic-talk-organizer — method, dependencies, limits

## What it does
Input: a case (`/input/case.json`) with source material (PDF/DOCX/MD/TXT), an optional work order / material JSON,
a target template (.pptx) and, for adapt/edit tasks, a starting deck. Output (in /app/output):
`presentation.pptx` (native, editable, template-based, speaker notes), `presentation.pdf`, `previews/slide-NN.png`
+ `contact_sheet.png`, `deck_plan.md`, `evidence_map.csv`, `speaker_script.md`, `qa_prep.md`, `change_log.md`,
`result.json` (all output_contract keys + case_id).

## Pipeline
1. `inspect_case.py` — file inventory, JSON inputs, per-page text (`=== [S1] page N ===`), digests (captions,
   headings, numeric and hedge sentences with pages), template/deck profile (layouts, placeholders, theme fonts and
   colours), tool probe, skeleton result.json.
2. The agent writes `plan.json` (goal, audience, storyline, slides with claim/bullets/figure/evidence/strength/
   notes/seconds, omitted content) and `qa.json`.
3. `check_plan.py` — verbatim quote search (normalised: ligatures, hyphenation, whitespace, page breaks), verified
   page per quote, numbers on slides vs source, slide count and time vs work order, notes vs bullets, bullet limits,
   figure refs vs detected captions, QA coverage. Errors block; warnings advise.
4. `build_deck.py` — python-pptx on the template (generate) or starting deck (adapt/edit: slides reused in place,
   reordered, unused removed; masters untouched). Layout chosen by role; figures cropped from the PDF around their
   captions (PyMuPDF: prose-boundary detection + drawing/image union); evidence footer; notes; size-only text fitting.
5. `render_check.py` — LibreOffice headless PDF export, PyMuPDF/pdftoppm previews, checks: slide count, notes,
   template master/theme parts byte-identical, PDF page count, titles rendered, off-page text, blank pages, fonts
   (pdffonts vs theme fonts vs fc-list).
6. `finalize.py` — result.json mapping (editable_source, export_artifact, content_map, compliance_checks,
   exceptions, status; any other contract key is filled by keyword: plan, QA, notes, facts, change records, sources).

## Dependencies
Python 3.8+ stdlib. Optional (probed, with fallbacks): python-pptx (else a stdlib minimal writer without template
inheritance), PyMuPDF (else pdftotext / pdftoppm), Pillow (contact sheet), LibreOffice (PDF export), poppler
(pdffonts, pdftoppm), fontconfig (fc-list), tesseract (OCR of scanned pages), rsvg-convert/ImageMagick/cairosvg (SVG).
No network access needed.

## Applies to / does not apply to
Applies: one or a few papers or research reports -> a talk of fixed audience, duration and slide count, on a given
template, with traceable claims. Does not: write new science, produce new plots from raw data (adjacent tasks), check
the visual design by eye (the model is text-only; previews are rendered for human review), guarantee crops of
figures that are split across pages or embedded as unusual vector groups (they become recorded placeholders).

## Self-check
Re-run `check_plan.py` (0 errors), open `evidence_map.csv` (all `quote_verified = yes`), `render_check.json`
(all pass or explained), PDF page count = slide count.

## Maintenance
Version 1.1 (2026-11). Changes in 1.1: sentence splitting no longer breaks after "Fig." / "Eq." / "et al."
(evidence quotes keep their figure labels); label queries in `find_evidence.py` return the caption and the citing
sentences; `check_plan.py` binds each shown figure to an evidence quote that cites it, flags a figure shown twice,
and keeps the inference label in the talk language; native tables get content-proportional column widths and
the largest font (<= 18 pt alone, <= 14 pt stacked) at which no word is broken; a table with >= 4 columns beside
bullets gets ~62% of the slide width. Scripts are independent; extend `NARRATIVE` rules in `reference/narrative_patterns.md` and
role-to-layout mapping in `build_deck.pick_layout`.

Version 1.2 (2026-11). Figure crops: paragraphs of a two-column body above or beside a full-width figure are no longer included in its crop (tables unchanged); when the region beside a caption is body text (caption printed on the page
facing the figure), `build_deck.py` takes the caption-less graphics block on the facing page (previous page first
when the caption sits in the top half) and logs `caption_page` and `page`. Template fixed text: master text that
names another occasion is either kept (`meta.template_text = "keep"`) or covered per slide with an opaque box carrying
the replacement text (master/layouts byte-identical); `check_plan.py` requires the decision, `render_check.py` records it.
