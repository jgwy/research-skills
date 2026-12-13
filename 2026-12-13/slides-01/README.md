# From paper evidence to an editable presentation

## Current workflow

Use Python 3.10 or later. With python-pptx, Pillow and PyMuPDF installed, the inspection command writes an index of captions, coordinates and extractable table grids. Run the document builder directly after preparing the JSON plan. Native category charts use the same panel allocation as figures and tables. The program renders a real preview with LibreOffice and uses Poppler tools to read fonts and mark potential presentation problems. The commands below use the standard hosted paths.

    python3 scripts/inspect_case.py /input/case.json
    python3 scripts/compose.py /app/work/plan.json --case /input/case.json

The plan schema, format-specific chart example and operator instructions are in templates/plan_schema.md and SKILL.md. Source table values, chart series, category labels and a CSV reference are included in the per-slide evidence file. Assets remain outside the Skill source. To use other directories, export SLIDE_WORK and SLIDE_OUT and pass the local case and plan paths. The four separate build, check, audit and finalization commands below are available for a stepwise review of each stage.

# paper-to-academic-slides: README

Purpose: convert one paper (PDF) into an academic talk that a reviewer can open, present, edit and trace: an editable
PPTX in the supplied master template, a PDF/PNG export, speaker notes, and a per-slide evidence map back to the
paper's figures, tables, sections and pages.

Scope: paper-to-slides conversion (storyline, slide claims, figure/table placement, notes, template compliance,
export). Out of scope: judging the paper's science, redrawing or beautifying figures, prose polishing.

## Inputs and outputs

- Input: `/input/case.json` (instruction, `output_contract`), the paper PDF, a template `.pptx/.potx` (optional),
  optional work order JSON. Paths are discovered by `inspect_case.py`.
- Output (`/app/output/`): `presentation.pptx`, `presentation.pdf`, `preview/slide-N.png`, `evidence_map.json/.csv`,
  `outline.md`, `speaker_notes.md`, `render_record.json`, `change_log.md`, `figures/` (crops used), `plan.json`,
  `check_report.json`, `result.json` (all contract keys + case_id; slide text and notes read back from the saved PPTX).

## Method

1. Digest (`paper_digest.py`): text per page; caption index (strong caption forms like `Figure 3.` / `FIG. 3.` /
   `Table 2 |` win over in-text mentions); figure crops = union of the image/vector drawing boxes above the caption
   in its column (text labels inside the graphic included); table crops = detected grid or the run of horizontal
   rules next to the caption (above or below); result sentences with numbers; conclusion and caveat sentences.
2. Plan (the agent): one claim per slide in the paper's contribution order, evidence attached per slide.
3. Build (`build_deck.py`): template layouts and placeholders, footer/slide-number copied from the layout, explicit
   font sizes found by a fit estimate (2 pt steps down to a floor), autofit off so PDF and PPTX agree, figures fitted
   by aspect ratio with label + page caption, a per-slide source line, notes in the notes page. Figure-on-top vs
   side-by-side is chosen per slide by the figure area each leaves while the bullets still fit (`build_log.json`).
4. Check (`check_deck.py`): independent re-read: slide count, titles, leftover placeholders, off-slide shapes,
   overflow estimate, font floor, layouts/theme vs template, footer, notes present and not a copy (trigram overlap),
   cited labels exist in the caption index, cited pages exist, numbers on slides found verbatim in the paper text;
   main-claim coverage; section/page agreement; dataset-number association; slide-title dataset vs the shown
   figure's dataset; editable-table values vs every extracted table (flags a mislabelled table); lines left in
   English in a CJK deck; figures too small to read;
   LibreOffice export, page count, PNG previews, fonts in the PDF vs theme fonts (substitution).
5. Fact audit (`audit_claims.py`): every slide statement is printed beside the closest sentence on the pages that
   slide cites (word and number overlap); the agent corrects statements whose sentence says something else.
6. Finalize (`finalize.py`): records and `result.json`; status is `completed` only without unresolved FAILs.

## Dependencies (probed at run time, with fallbacks)

Python 3 stdlib; python-pptx if present (otherwise the bundled stdlib OOXML writer `ooxml_build.py` builds the deck; the checker always reads the deck with the stdlib `deckread.py`); PyMuPDF (crops, table grids, rendered-text
checks; falls back to pdftotext + pdftoppm caption-band crops); poppler (`pdftotext`, `pdftoppm`, `pdfinfo`, `pdffonts`); LibreOffice
`soffice` for the PDF export; `qpdf` for encrypted PDFs; `tesseract` for scanned PDFs; `fc-match` for font discovery.

## Limits

- Crops are heuristic: a figure whose caption is far from the graphic, or multi-figure pages with unusual layouts,
  may crop too much or too little. The digest marks band guesses (`band-guess`).
- The fit check is an estimate from character widths, not a layout engine; the rendered PDF is the final arbiter.
- A plan quote is looked up in the extracted text; one that starts right after "±" or a minus sign (cutting the sign
  off) is reported as not found even when the digits are on the page.
- The number audit finds tokens verbatim; values typeset with superscripts/uncertainties may extract oddly.
- Editing an existing starting deck is supported only as "rebuild in its master" (`template` = the deck).

## Reusable resources

- `templates/talk_outline_template.md`: page-level outline (slot, role, claim, evidence, notes) for any talk length.
- `templates/evidence_map_template.csv`: the evidence-map columns `finalize.py` writes, with placeholder rows.
- `templates/review_checklist.md`: the manual review pass (storyline, numbers, figures, traceability, notes,
  template, records).

## Self-check

Run the commands in `examples/minimal_example.md`; `check_deck.py` must print `FAIL 0` and a PDF path.

## Maintenance

Version 1.3 (2026-12). Change log for the skill itself: keep it in this file.
1.3: fact audit step (`audit_claims.py`); the agent reads the method/results text, not only the digest; captions,
source lines and table captions at the body-font floor (no sub-floor text); crops drop running headers and white
margins; results slides at most 3 bullets.
1.2: result.json carries bullets, full notes and located quotes; used crops and the plan are delivered; claim
candidates without cross-reference lines, formula debris and the reference list; how each was matched is recorded.
1.1: area-based figure arrangement, larger text on text-only slides, 110 dpi previews, table-provenance,
title-dataset and language checks, cross-language claim coverage by cited page. Report crop failures with the PDF page
and caption so `paper_digest.py` heuristics can be extended.
