---
name: template-faithful-academic-deck
description: "Required for every 学术 PPT 模板与格式适配 (academic PPT template adaptation) case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Builds an editable pptx on the given template's own masters/layouts/placeholders from a paper (+ optional starting deck), with fitted text, undistorted figures, notes, a page-level evidence map, PDF export, previews, render checks and result.json."
---

# template-faithful-academic-deck (tfdeck)

**Start here.** Read this whole file before any other tool call on the case, then follow its steps in order with the bundled scripts; do not hand-build the deliverables or write your own generator scripts.

`SK=/skills/weekly-skill` (if installed elsewhere, use the directory holding this SKILL.md).
Budget: 64 requests / 900 s / 16K tokens per reply. This recipe needs about 10-16 requests.
Never spawn subagents, never use web search, never call `read_image` (the model is text-only here).
Do not read `scripts/ppt.py` or `scripts/ooxml_lite.py` (large; everything you need is here) and do not write your own pptx code.

What the tool does that a plain agent does not: it builds every slide **on the template's own layouts**
(placeholders inherit position, theme fonts and colours; no restyling, no font faces set on runs), removes the
template's sample slides, clones footer/slide-number placeholders from each layout, fits text by an explicit
size ladder instead of shrinking to unreadable sizes, crops paper figures/tables at their captions and
contain-fits them (aspect error checked < 1 %), verifies every quoted source fragment and number against the
paper text, exports with LibreOffice, then re-checks the PDF (page count, titles per page, text off page,
font substitution) and writes the evidence map and change record.

## Run recipe

1. **Init (1 request).** `python3 $SK/scripts/ppt.py init`
   Writes a skeleton `/app/output/result.json` at once (all `output_contract` keys + `case_id`), profiles the
   template (layouts, placeholder kinds, theme fonts/colours, role -> layout map and any FALLBACK), digests every
   paper into `/app/work/ppt/digest_NN.md` with paragraph ids `p<page>.<n>`, crops figures/tables (`fig2`,
   `tab1`, ...; each with the text found inside the crop), digests any starting deck (`sd1`, `sd2`, ... with its
   pictures `sd3-1`). It prints the workorder (slide count, duration, audience, language, mode, requirements).
   If the workorder or case says more than the printout shows, `cat` that file.
2. **Read (1 request).** Read ALL digest files in ONE turn (parallel reads). Each is < 7000 chars.
3. **Write the plan in 2 pieces (2 requests).** First `/app/work/plan.md` (header + the first half of the
   slides), then append the rest with `cat >> /app/work/plan.md <<'EOF'` (keep each reply well under 16K
   tokens; plan once, then write). Format below.
4. **Build (1 request).** `python3 $SK/scripts/ppt.py build` (builds pptx, static checks, starts the PDF export,
   waits up to 40 s, runs render checks, rewrites result.json). If it prints `EXPORT still running`, run
   `python3 $SK/scripts/ppt.py finish`.
5. **Fix (1-3 rounds).** Fix every `ERROR` line by editing only the named slides in plan.md (edit tool, or
   `cat >` to rewrite the file), then rebuild. Fix `WARN` lines about overflow, unverified numbers and figure
   mismatches, and every `render slide N: text blocks overlap` (the rendered body ran into the caption or footer:
   cut words on that slide). Skip cosmetic WARNs after 600 s.
6. **Finish** when the build reports `status=completed` (or after 750 s with the best build you have). Use at most
   4 builds; a title WARN on a small title box is fixed once by cutting the title to the printed budget. Reply with
   a 5-line summary. Do not hand-edit result.json; put extra values in plan.md `result.<field>:` lines and rebuild.

Never stop without a build: a partial plan still yields a valid pptx, an honest result.json and its limits.

**Template master text.** `init` lists fixed text baked into the template master (e.g. a footer naming a group,
course or occasion; `MASTER TEXT`). It shows on every slide and the tool never edits the master. Decide in the plan
header: `master_text: keep` when it suits this talk's occasion and audience, else `master_text: <short text for this
talk>`, which covers it on each slide with a box in the background colour (recorded; master unchanged). Where the
layout's footer slot overlaps that master text, the plan `footer:` is not placed there (no overprinting).

## Plan format (single source of truth, `/app/work/plan.md`)

```
deck: <deck title>
lang: en            (en | zh: language of the slide text; follow the workorder/case)
footer: <short footer text, e.g. venue | short paper name>
master_text: keep | <text for this talk>   (only when init reports MASTER TEXT: fixed text baked into the template master)
storyline: <one line: question -> method -> results -> limits -> takeaway>
result.<contract_field>: <optional value for a contract field the tool cannot fill itself>
## 1 [title] <talk title>
subtitle: <authors / venue / presenter line>
notes: <what to say, 2-4 sentences>
src: p1
## 2 [content] <claim-style title: a full statement, not a topic word>
- <bullet, <= 18 words (<= 30 CJK chars)> @p2.3 "verbatim fragment from that paragraph, 4-15 words"
  - <sub-bullet> @p3.1
notes: <speaker script for this slide>
src: p2; p3
time: 1.0
## 3 [content] <claim title referring to the figure, e.g. "Fig. 6: signal fades within an hour">
- <bullet> @p4.2 "..."
fig: fig6
notes: ...
src: p4, Fig. 6
## 4 [figure] <claim title>
fig: fig8
caption: Fig. 8 (paper p.7): <short caption in deck language>
notes: ...
src: p7, Fig. 8
## 5 [section] <section name>
subtitle: <one line>
## 9 [closing] <take-home message>
- ...
```

Roles: `title`, `section`, `content` (bullets; with `fig:` it becomes text + figure on the two-content layout),
`figure` (picture layout; 1-2 figures; optional bullets), `two`, `title_only`, `closing`.
Optional per slide: `layout: <exact template layout name>` to force a layout; `from: sd3` and
`change: <what changed vs the starting slide>` in adapt mode; `time: <minutes>`.

Rules:
1. **Slide count, duration, audience, language and mode come from the workorder/case**: produce exactly the
   required number of slides; `time:` values should sum to the duration (else the tool spreads it).
2. **Main line:** title -> question/motivation -> method (1-3) -> results with figures/tables (3-5) ->
   limitations/uncertainty (own slide, from the paper's own statements) -> conclusion/take-home. Every content
   slide title is a claim the slide proves.
3. **Evidence:** every bullet carries `@<para id>`; key numbers and claims also carry a verbatim quote in the
   paper's language copied from the digest (the tool verifies it and corrects the id). Never invent numbers;
   keep units and conditions. A number not in the source is flagged; remove or fix it. Powers appear in the digest as `10^7`
   (recovered superscripts): write them as 10^7 or 10⁷, never as a flat 107. Text that cites Fig./Table N must show
   that same figure/table (the build reports an ERROR otherwise).
4. **Figures:** use ids from the init list; check its `crop text`. If a crop is `SUSPECT` or its crop text does
   not match the caption, use `page<N>` (whole paper page N) instead, or show the table's numbers as bullets.
   Mention a figure in text only with the same number it has in the paper.
   Every results slide shows the paper figure or table it discusses (`fig:`), so a deck normally carries
   3-5 paper figures/tables; method slides show the paper's schematic when one exists.
5. **Text fit:** <= 6 bullets per slide, <= 18 words each; the tool ladders sizes (title 44->20 pt, body 32->14
   pt) and flags overflow at the 14 pt floor: then cut words or move content, never add tiny text.
6. **Template:** do not ask for colours or fonts; the theme supplies them. Template gaps (no picture layout,
   no two-content layout, missing footer placeholders) are handled by recorded fallbacks; mention them in notes
   only if the audience must know.
7. **Adapt mode** (starting deck present): keep each old slide's intent (`from: sdN`), fix its facts against the
   paper, add `change:` lines; the old deck's direct formatting is dropped in favour of the template.
8. **Notes:** every slide has `notes:` (what to say; for zh decks write notes in Chinese).

## Outputs (all under /app/output)

| file | content |
|---|---|
| `presentation.pptx` | native editable deck built on the template masters/layouts, notes on every slide |
| `presentation.pdf`, `preview/slide-NN.png` | LibreOffice export and 60-dpi page previews |
| `content_map.json` | per slide: layout, claims with source ids, quote check, unverified numbers, figures (source page, caption, aspect error), source locator, notes length, time, change vs starting deck |
| `render_record.json` | inputs with hashes, template profile, export status, font substitutions, inheritance audit (layout + inherited placeholders + no explicit font faces per slide), per-slide changes and overrides, rerun command |
| `slide_plan.md` | the plan the deck was built from |
| `result.json` | every `output_contract` field + `case_id`, `status`, `uncertainty`, `artifacts` |

`status` is `completed` only if the pptx exists, no ERROR remains and the PDF export passed; otherwise
`partial` with the reasons in the exceptions field.

## Exceptions and how they are handled

| situation | handling |
|---|---|
| no template found | python-pptx default master used, `template_missing` exception, status partial |
| template lacks a picture / two-content / section layout | role fallback printed at init and recorded (`role_fallbacks`) |
| layout lacks footer or slide-number placeholders | not invented on the slide; recorded in checks |
| text too long | size ladder; at the floor an overflow WARN, fix by shortening |
| figure crop wrong or missing | `SUSPECT` flag + crop text; use `page<N>` or table numbers as text |
| theme font not installed | pptx keeps the theme font; PDF substitution (from `pdffonts` / `fc-match`) recorded |
| LibreOffice missing or slow | `finish` waits again; else export exception, status partial, pptx still delivered |
| python-pptx missing | nothing is installed: the bundled stdlib writer `scripts/ooxml_lite.py` edits the template package directly (same layouts, placeholders, pictures, footers, notes); `writer` is printed at init and recorded |
| PDF without text layer | tesseract OCR of the first pages if available, recorded |

More detail: `docs/METHOD.md` (rules, ladders, checks, limits) and `examples/` (a synthetic minimal example,
marked as an example).
