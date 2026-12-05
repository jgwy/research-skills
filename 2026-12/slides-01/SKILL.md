---
name: paper-to-academic-slides
description: "Required for every 论文转学术 PPT (paper-to-academic-slides) case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Builds an editable PPTX in the supplied master template from a paper PDF: one claim per slide, original figure crops with label and page, speaker notes, per-slide evidence map, PDF/PNG export, and checks of fit, template, notes and numbers against the paper."
---

# Paper to academic slides (template-bound, evidence-mapped)

**Start here.** Read this whole file before any other tool call on the case, then follow its steps in order with the bundled scripts; do not hand-build the deliverables or write your own generator scripts.

What this skill adds over a plain agent: the paper is digested into a page-located index (captions, headings, number
sentences, cropped figures); the deck is built in the template's own layouts and placeholders (footer, theme fonts and
colours inherited, sample slides removed); and a checker re-opens the result and verifies fit, template compliance,
notes, figure/table labels, page numbers and every number on a slide against the paper text before you finish.

## Editable evidence charts from a printed table

When the work order requests editable data, transcribe a rectangular source table into a UTF-8 CSV. The first column holds category labels; each remaining column names one series in the same unit. Preserve blank measurements. Keep the source CSV beside the presentation. After the base build, use an explicitly reserved empty text shape or placeholder as the panel, identified by its unique PowerPoint Selection Pane name. Run `python3 scripts/chart_source.py base.pptx evidence.csv editable.pptx --slide N --shape "Data panel" --mode insert --type column --unit "Quantity (unit)" --source "file, page, table" --receipt evidence-chart.json`. The result has a native chart and editable embedded workbook in the template's panel. Select line only when the ordered categories justify it. Figure-only evidence without available source values stays as the attributed source figure. Re-render the final deck and point the case result and evidence map to the edited file.


## Hard rules (budget: 64 requests, 900 s, 16k tokens per reply)

- Do not start subagents/tasks, do not use web search or fetch, do not pip install anything. Work only from /input files.
- Keep every reply short: no reply longer than ~6k tokens. The plan file is the only long write. Decide the
  storyline in one short pass (no drafts, no re-planning); one fix round after the first check unless a FAIL remains.
- Never read the bundled scripts' source code (no `sed`/`cat` of `/skills/weekly-skill/scripts/*`): this file and
  `templates/plan_schema.md` describe everything you need, and reading the code costs requests and minutes.
  Do not run `--help` on them either. Aim to finish in about 25-35 tool calls and 8-10 minutes; spend the time on
  reading the paper (step 2) and the fact audit (step 5), not on layout. The scripts write a contract-complete `/app/output/result.json` early
  (step 1) and again at the end (step 6); never leave the run without step 6.
- Facts come only from the paper. Never invent numbers, units, sample sizes, figure numbers or citations. If something
  is missing or unreadable, say so in `exceptions` / `uncertainty` instead of filling it in.
- Work from text, not from pictures. Choose figures by their caption text and the digest's USE / NO IMAGE verdict,
  which is final; never open, measure or analyse image files (no PIL / pdfimages checks).

Scripts live in `/skills/weekly-skill/scripts/` (call them as `python3 /skills/weekly-skill/scripts/<name>.py`).

## Step 1: inspect the case (1 call)

`python3 /skills/weekly-skill/scripts/inspect_case.py /input/case.json`

Prints the instruction, contract keys, side JSON (work orders such as `artifacts/slide-workorder.json`), the files, the
template's layouts and fonts, and digests the paper into `/app/work/paper/`. Read the printed constraints and then the
instruction text itself: the slide count, audience, duration, language, template, notes and figure rules stated in the
case or work order are binding. If the case gives an exact slide count, the deck has exactly that many slides.

## Step 2: read the digest, then the paper body (4-7 calls)

- `sed -n 1,70p /app/work/paper/digest.md`, then `sed -n 71,200p /app/work/paper/digest.md`.
  It has: title block, abstract, section headings with pages, every figure/table caption with page and crop image
  path, result sentences with numbers, conclusion and limitation sentences.
- Then read the body text behind your slides: the method section, every results section you will put on a slide,
  and the discussion/conclusion, in 2-4 `sed -n` reads of `/app/work/paper/pages.txt` (page markers are
  `=== pN ===`; `grep -n "=== p" /app/work/paper/pages.txt` gives the line of each page). Skip references and long
  proofs. Most slide errors come from writing a claim from a caption or a heading without the sentence that states it.
- For an exact number: `grep -n "keyword" /app/work/paper/pages.txt | head -20`. Table values:
  `/app/work/paper/tables/table_N.csv` when present.

## Step 3: storyline and slide budget (think, no tool call)

Build the talk from the paper's own contribution, not its section order:
problem and why it matters -> gap / what was missing -> key idea and method -> 2-4 key results, each tied to one
figure or table -> what it means (conclusion) -> limitations / open questions (from the paper's own caveats).

Coverage: the digest lists **main-claim candidates** C1, C2, ... (abstract and conclusion claim sentences,
result-section headings). Every candidate must appear on a slide; `check_deck.py` verifies this itself from the slide
text (numbers, key words, cited pages) and warns on any candidate no slide carries. Merge related secondary claims
onto one slide (one bullet each, each with its source) rather than dropping them; notes do not count as coverage.
For a slide that states a candidate in other words (e.g. a translated slide), map it in plan.json
`"coverage": {"C3": 5, "C4": 5}`; a mapping is accepted only when that slide's sources cite the candidate's page.

Default budget for N slides (adapt to the work order's required sections): 1 title; 1 problem/motivation;
1-2 method; N-5 to N-4 results; 1 limitations/discussion; 1 conclusion/take-home. Exactly one closing slide: the
take-home messages and open questions go on the same slide; never a "conclusion" slide followed by a "summary"
slide (use the freed slot for an uncovered claim). No agenda, "thank you" or Q&A slide
unless the case asks for it or N leaves room. Minutes per slide = duration / N (title and closing get less).

## Step 4: write `/app/work/plan.json` (1 write)

Schema: `templates/plan_schema.md`. A complete small example: `examples/minimal_example.md` (fictional paper).
Rules (many are checked by `check_deck.py`):

- Slide title = the slide's claim as a short sentence (<= 12 English words or <= 26 Chinese characters).
  `claim` repeats it in full if the title had to be shortened.
- 2-4 bullets, phrases not paragraphs (<= 14 words or <= 28 Chinese characters each), at most one sub-level.
  Never paste abstract sentences. Never put "Source:/出处:" lines in bullets: `sources` prints its own source line.
- State what the paper states, with its scope: which method wins on which dataset (never merge two datasets into one
  verdict), the direction of every effect, and the assumptions of a theorem (e.g. linear, steady-state, isotropic). Where
  the paper's wording is informal or ambiguous (e.g. "a modest dose" that means a value below a stated threshold), write the explicit
  value or condition instead of the adjective. The same holds for the notes: every fact in a note comes from the paper.
- Numbers, units, conditions, method and dataset names copied verbatim from the paper (digest or grep). Write
  a value with unequal upper and lower errors as value (+upper/−lower) unit, never as one run of signs; write powers with a visible exponent (`2.0 × 10⁻¹⁹`, PDF text extraction drops superscripts,
  so `10−19` in pages.txt means 10⁻¹⁹). Keep dates and
  conditions attached to the value they belong to. A number
  you computed (e.g. a ratio) goes in `derived_numbers` with how it was derived, or leave it out.
- Every number names its condition on the slide: dataset, split/test set, metric and unit (e.g. "dataset D,
  test split, metric M: value A vs value B"). Before writing a number, grep it and confirm the table/figure/section it sits in is
  the one you cite; the checker warns when a number is not on any page the slide's sources cite.
- Results slides: at most 3 bullets, each a finding with its number and condition, plus the one figure or table that
  is the evidence for the title claim (more detail goes to the notes, so the figure gets the space). One figure per slide (two only when both are small schematics); the
  checker warns when a figure is too small to read.
- Results slides carry their evidence: `figure` with the crop `path` from the digest, the paper `label`
  (exactly as in the caption index, e.g. "Fig. N", "Table N"), `page`, a short `caption` (<= 10 words; it is set at the body-font floor) and
  `"schematic": true` for diagrams/illustrations so they are not read as data. Use original crops; never redraw or
  re-plot data. The figure on a slide must be the evidence for that slide's title claim and must be cited in its
  `sources` (checked); a figure about a different experiment is worse than no figure. Show each figure on one slide only; a slide whose claim no figure supports is text-only
  (or carries a small editable table) rather than repeating a figure. For a small key table (<= 6 rows x 5 cols) you may rebuild it as an editable `table` with values
  copied exactly from that table (cite the table the values are in: the checker compares them with every
  extracted table); otherwise use the table crop image. Bullets next to a table or figure interpret it (the
  comparison, the trend, the condition), they do not repeat its cells.
- `sources` on every slide except title: e.g. `["Fig. N (p.P)", "Sec. S (p.P)", "Table N (p.P)"]`. Cite only
  labels that exist in the digest's caption list; at most 3 locations per slide (the source line is one line at the
  body-font floor; the evidence map keeps everything). Work the text into the claim, do not cite what you did not use.
- `notes` on every slide, 40-80 words (Chinese: 60-140 characters), in the slide language: a transition from the
  previous slide, what to point at and emphasise, the condition/caveat behind the number, and one likely audience
  question with the paper evidence for the answer. Notes must add to the slide, never restate its bullets, and
  must only point at what is on the slide (no "table on the right" unless there is one; never mention files or tools).
- Leave `arrangement` out: the builder measures both arrangements (figure on top vs side-by-side) and picks the
  one that gives the figure the larger readable area while the bullets still fit; build_log.json records it.
- Do not set `footer` (the template's own footer text is kept) unless the case asks for a footer text.
- Do not override template fonts or colours; the builder inherits them. Keep `template` = the case's template path
  (absolute, e.g. `/input/artifacts/target-template.pptx`). If none is supplied, set `template` to null and record
  "no template supplied: default 16:9 master used" in `exceptions`.
- Title slide: the paper's own title verbatim (do not rename it to a catchier talk title; in a translated deck put
  the translated title as the slide title and the original title as the first subtitle line; checked), then
  authors, affiliation, venue, year and identifiers exactly as printed in the PDF (first page text in the digest). Never add a venue, conference, year or date the PDF does not print; the checker flags years and acronyms on slides that are not in the paper.
- Language: write slides and notes in the language the case asks for (translate paper sentences; never paste an
  English sentence into a Chinese deck; a translated deck gives each content slide one `quotes` entry, see the schema); keep model names, dataset names, symbols, units and numbers exactly as
  in the paper. A slide title that names a dataset must show that dataset's figure/table (checked).

## Step 5: build, check, audit, fix (4-9 calls)

1. `python3 /skills/weekly-skill/scripts/build_deck.py /app/work/plan.json`
   Prints the layout and font size per slide and warnings (overflow, small figure, long caption).
2. `python3 /skills/weekly-skill/scripts/check_deck.py --plan /app/work/plan.json`
   Re-opens the PPTX, exports PDF + PNG previews with LibreOffice and prints FAIL/WARN lines. If it says soffice
   timed out, run it once more (the first start is slow).
3. Fact audit (1 call): `python3 /skills/weekly-skill/scripts/audit_claims.py`
   prints every slide statement next to the closest sentence on the pages that slide cites (or NO MATCH). Read each
   pair: fix any statement whose sentence says something else (direction, condition, dataset, winner, unit, symbol),
   and any NO MATCH you cannot back with a cited page. This is the main correctness step; do it even when the
   checker passes.
4. Fix with small targeted edits to plan.json (the edit tool, or a short python snippet that changes the named
   fields); never rewrite the whole plan file. Obey the checker's TIME line: past ~9 minutes, finalize at once.
   Fix every FAIL and every audit mismatch in plan.json (shorten text, split nothing beyond the slide count, correct a label or number, add
   notes or sources), set `revision_note`, rebuild and re-check. At most 2 fix rounds. For a "number not found
   verbatim" WARN: grep pages.txt; correct it, or move it to `derived_numbers` with the derivation, or drop it.
   Extraction quirks (a substituted glyph, a lost superscript) are not errors; quote the paper's value as typeset.

## Step 6: finalize (1 call), then stop

`python3 /skills/weekly-skill/scripts/finalize.py`

Writes `evidence_map.json/.csv`, `outline.md`, `speaker_notes.md`, `render_record.json`, `change_log.md` and
`result.json` (every contract key filled, status `completed` only when PPTX + PDF exist and no FAIL remains,
otherwise `partial` with the open items in `exceptions`). Put case-specific items into plan.json before finalizing:
`exceptions` (e.g. a figure that could not be cropped, a font substituted, a slide-count conflict), `uncertainty`
(what you could not verify), `changes` (decisions such as "merged two sections into one slide because of the
slide limit"). Then reply with 3-6 lines: files written, status, open items. Do not paste the deck.

## Exceptions: detect and handle

| situation | what the scripts do | what you do |
|---|---|---|
| encrypted / password PDF | digest tries empty password and qpdf, reports in `problems` | if still unreadable: no content slides from guesswork; status `failed`/`partial` with the reason |
| scanned PDF, no text layer | OCR (tesseract) fallback, flagged in the digest header | verify each quoted number by grep; note OCR in `uncertainty` |
| figure not cropped / formula is an image | digest lists "no crop" | use the caption text + a short description, or the page render; say so in `exceptions` |
| no template / template lacks a layout | builder falls back to the closest layout or text boxes and logs it | record it in `exceptions` |
| text does not fit | builder shrinks to the floor (`min_font_pt`), then warns | cut words; never go below the floor |
| font in the template not installed | checker reports the renderer's substitution | record it (render record does this automatically) |
| slide count or time conflicts with content | — | keep the count; merge or drop low-value content; log it in `changes` |
| python-pptx missing | builder switches to the bundled stdlib OOXML writer (same plan, template layouts, notes) | nothing; finalize records the engine |
| PyMuPDF missing | digest uses pdftotext + pdftoppm; crops are caption-band guesses with a deterministic USE / NO IMAGE verdict | take the verdict; NO IMAGE -> cite the caption or rebuild a small table from pages.txt; note it |

## Files

- `scripts/inspect_case.py` case + template inventory (stdlib OOXML reader), skeleton result.json
- `scripts/paper_digest.py` PDF -> pages.txt, digest.md, captions.json, figure/table crops, table CSVs
- `scripts/build_deck.py` plan.json -> PPTX in the template (python-pptx; else `scripts/ooxml_build.py`, stdlib)
- `scripts/deckread.py`, `scripts/fitlib.py` stdlib deck reader and text-fit helpers (checker, both builders)
- `scripts/check_deck.py` independent checks + LibreOffice PDF/PNG export
- `scripts/audit_claims.py` fact audit: each slide statement beside the closest sentence on its cited pages
- `scripts/finalize.py` evidence map, outline, notes, render record, change log, result.json
- `templates/plan_schema.md` plan fields; `examples/minimal_example.md` worked example (fictional, marked as example)
- `templates/talk_outline_template.md`, `templates/evidence_map_template.csv`, `templates/review_checklist.md`
  reusable outline, evidence-map and review templates for people re-using or auditing a deck (not needed during a run)
- `README.md` purpose, method, dependencies, limits, maintenance

## Revising styled chart data

Refresh by series name and category label through chart_source.py. Align each physical series with its column header and preserve unique flat category labels when reordering rows. Named series retain their existing visual identity. Custom markers, point colors and individual labels follow their category. Added series use the theme defaults. Supply explicit data ranges for custom error bars or externally linked labels. Speaker notes remain in the source slide.
