---
name: figure-text-fix
description: "Required for every 文字修正与中英双语排版 case (/input/case.json + original.png: fix wrong words or formulas, delete labels, translate or relabel English/Chinese in a raster figure): read this SKILL.md first (if the skill tool fails: cat /skills/weekly-skill/SKILL.md). The model cannot view images; the bundled script finds text by OCR, erases and retypesets it in rule fonts at the measured size and baseline, verifies, and writes all deliverables."
---

# Figure text correction and Chinese-English typesetting

You cannot look at the image (`read_image` fails for this model). Do not reconstruct the figure with pixel
statistics, ASCII renderings or crop-by-crop OCR experiments: that burns the 900 s budget and leaves no
deliverable. The script below already does location, erasing, typesetting and checking. **Have figure.png,
labels_check.json and result.json written by your 8th tool call**, then improve.

Tool: `T=/skills/weekly-skill/g04.py` (run with `python3 $T ...`). It edits only the boxes it is given; every
other pixel stays identical. Outputs default to `/app/output/figure.png`, `/app/output/labels_check.json`,
plan in `/app/work/plan.json`.

## Steps

1. **Read** in one call: `/input/case.json`, `/input/task.md`, `/input/font_rules.json`,
   `/input/capability_scope.json`, plus `/input/terms.json` or other listed inputs. Note each requested change,
   protected look-alikes, the labels_check fields the task asks for, and the font style the rules want
   (Arial / Helvetica / 黑体 / 思源黑体 -> `sans`; Times New Roman / 宋体 -> `serif`; follow the rules, and when they
   say keep the original font, use the style the original looks like: sans unless told otherwise).
2. **Make the first complete result** (never open g04.py; everything you need is on this page) with the command that fits the case:
   - Wrong token(s) repeated anywhere (spelling, abbreviation, wrong word):
     `python3 $T replace /input/original.png --pair "OLD=>NEW" [--pair "OLD2=>NEW2"] --style sans`
     finds every OCR word containing OLD, replaces only that token, keeps its size/weight/colour/baseline,
     applies and verifies. It prints look-alikes it left alone and uncertain OCR matches to inspect.
   - Whole-string rewrites (a formula, a sensor name, a long title) and deletions, quoted in the task:
     `python3 $T edit /input/original.png --line "OLD STRING=>NEW STRING" [--line ...] [--delete "LABEL"] --style sans`
     Copy OLD and NEW literally from task.md (true minus `−`, Greek, subscripts). OCR locates each string
     (fuzzy, it prints the match and ratio), the rewrite keeps the old size, weight, colour and position and
     stays inside its box; a deletion rebuilds the background and continues lines passing under the label.
     Add `--all` when the same string occurs several times. Mixed case (a token fix plus rewrites): run
     `replace` first, then `edit ... --append` so both land in one plan, one figure and one labels_check.
   - Translation by a glossary (terms / 词表 file):
     `python3 $T translate /input/original.png --terms /input/terms.json --style serif`
     groups OCR lines into labels, substitutes confirmed terms (longest first, tolerant of OCR misreads), keeps
     keep-English terms, formulas and numbers, leaves phrases missing from the glossary in English with
     `needs_confirmation`, gives labels of one level one size, wraps inside the node, applies, verifies and
     writes labels_check.json (id, source_en, target_zh, term_source, bbox, font, size_px, fits_in_shape,
     verified, plus `untranslated` and `unchanged_labels`). Read its `CHECK` lines: OCR turns θ into 0/8 and
     ε into €; re-run the same command adding `--set "L05=学习率衰减 η"` per wrong label (exact literal from
     task.md). That is the whole edit loop; you do not need to read g04.py.
   - Anything the commands above cannot locate (relabeling without a glossary, unusual layouts):
     `python3 $T skeleton /input/original.png --style serif` writes a plan with one edit per OCR line
     (`L01`, `L02`, ... with box and OCR text). Edit `/app/work/plan.json` with one small Python snippet: set
     `"text"` for each line to change (leave `null` to keep a line unchanged), set `"action": "delete"` for a
     label to remove, put the exact old string in `original_text` when OCR misread it, and add case fields under
     `"extra"`. Then `python3 $T apply /app/work/plan.json && python3 $T verify /app/work/plan.json`.
   - Manual fallback: add more edits to the same plan (copy boxes from
     `python3 $T scan /input/original.png --find "TEXT"`, which prints every OCR line with its box) and re-run
     `apply` + `verify` on the plan.
   - Finally `python3 $T finish` writes `/app/output/result.json` (`case_id` + every output_contract key).
3. **Check the printout, not the picture.** `verify` gives per item `ocr_readback`, `ocr_similarity`,
   `verified`, plus `changed_pixels_outside_edits` (must be 0) and `size_unchanged`. Count the items against the
   occurrences the task implies (title, box text, English subtitle, arrow note, legend). Fix and re-run when:
   an occurrence is missing (add an edit with its scan box), `warning: no ink found` (box misses the text),
   `wider than max_width` (shorten the line split or give `"lines": [..]`), OCR readback differs (check the literal
   and box; single CJK characters and Greek letters often read badly; then say so rather than claim success).
4. **Shape labels_check.json to the case.** Load the draft, add or rename keys so every field the task lists is
   present with those exact names (for example original_text, corrected_text, bbox, font, size_px, verified,
   term_source, needs_confirmation, untouched, total_corrections), keep the measured values (size_px, bbox, font, verified, ocr_readback exactly as the script wrote them; never
   reset them to null), and write it back.
   Re-run `finish` if you add result fields.

## Edit fields (plan.json)

`box` [x0,y0,x1,y1] must contain all old ink of that string, with plain background on its border.
`original_text` drives size, weight and baseline matching. `align`: `left` keeps the old left edge (a token
inside a line), `center` keeps the centre (`center_x`: number or `auto` = centre of the free span around the
label, e.g. the node), `right` the right edge. `max_width` (`auto` = free span minus padding) with `wrap: true`
breaks a long label into two lines at a phrase boundary; `min_scale` (default 0.9) bounds shrinking; `lines`
forces line breaks. `style` sans/serif, or `latin_font` / `cjk_font` roles from `python3 $T fonts` (e.g.
`latin_serif_italic` for italic variables). `size`, `bold`, `color` default to measured `auto`. `fill`
(`auto` / `vertical` / `horizontal` / `#rrggbb`) controls background reconstruction; auto follows gradients and
continues lines that pass behind the text. Only text-coloured pixels are erased, so crossing guides survive.

## Rules that decide the result

- Edit in place; never redraw, regenerate or re-plot the figure, and keep its size. Touch only requested text.
- Every occurrence of a wrong token is fixed; look-alikes named as correct stay unchanged and are listed as
  untouched in labels_check with their boxes.
- Scientific notation stays exact: true minus `−`, `≥`, `±`, `×`, `²`, subscripts, Greek letters, unit spacing.
  Formulas, variable names and numbers are never translated.
- Glossary cases: use the confirmed term verbatim; keep-English items stay English inside the Chinese label;
  a phrase missing from the glossary stays English and is marked `needs_confirmation` (do not invent a
  translation). Labels of one level keep one size; wrap rather than shrink below the allowed size.
- Mixed Chinese/English text: the script sets Latin, digits and units in the Latin face and Chinese in the CJK
  face, and refuses fonts lacking a glyph (no tofu). Record the font files it used.
- Deleting a label: confirm in verify that the region changed and say whether a line beneath was continued.
- Report honestly: `verified` means OCR readback matched; never mark an unread item as passed.

## Without tesseract

`scan`, `replace`, `edit`, `translate` and `skeleton` stop with a message. Then write plan.json by hand from coordinates you derive
with numpy (rows/columns whose colour differs from the background), run `apply`, and record `verified: null`.
