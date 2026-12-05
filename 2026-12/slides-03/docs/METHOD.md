# tfdeck method, parameters and limits

Version: tfdeck 1.2.0 (scripts/ppt.py + scripts/ooxml_lite.py). Python 3.8+. The pptx is written with python-pptx
when it is importable, otherwise with the bundled stdlib writer `ooxml_lite.py` (zipfile + xml.etree): it opens the
template package, drops its slides (and their notes, section and custom-show references), adds slides whose
relationship points at a template layout and whose placeholders carry the layout's `type`/`idx` with empty
geometry (so position and style inherit), embeds images, clones footer/slide-number placeholders, writes notes
slides (creating a minimal notes master when the template has none) and updates content types; presentation.xml is
edited at string level so all original namespace declarations survive. Nothing is ever pip-installed. Optional:
PyMuPDF (figure crops, render checks), Pillow (image sizes; a stdlib PNG/JPEG/GIF/BMP header reader is the
fallback), poppler-utils (pdftotext, pdftoppm, pdffonts, pdfinfo), LibreOffice (`soffice`) for the PDF export,
fontconfig (`fc-match`) for font substitution reporting, tesseract for scanned PDFs. Every optional tool is
probed with `command -v` / import and has a fallback; nothing is downloaded or installed.

Paths can be redirected for local use: `TFDECK_INPUT` (default /input), `TFDECK_OUTPUT` (/app/output),
`TFDECK_WORK` (/app/work).

## 1. Template adaptation (master -> layout -> placeholder)

- The template file is opened as the deck itself, so masters, layouts, theme (fonts, colours, background) are
  the template's own parts. Sample slides inside the template are removed (relationships dropped); masters and
  layouts are untouched.
- Layout choice per slide role is derived from placeholder kinds and layout names (English and Chinese names):
  title = has subtitle or is named cover/title slide/封面; content = title + one body; two = title + two bodies;
  figure = has a picture placeholder; section = named section/节; title_only = title and no body.
  A missing role falls back in a fixed order and the fallback is printed and recorded (`role_fallbacks`).
  `layout: <name>` in the plan forces a specific layout.
- Text is written into the slide placeholders that inherit from the layout (same `idx`), so position, size,
  font face and colour come from the template. The tool never sets a font face or colour on runs; it sets a
  size only when the ladder had to step down (recorded per slide in `overrides`).
- Footer and slide-number placeholders are cloned from the slide's layout with their geometry removed, so they
  inherit position and style; the slide-number field renders the real page number. The title slide is exempt.
- After saving, the deck is re-opened and audited: each slide's layout exists in the template, the count of
  slide placeholders whose idx exists on the layout (inherited), and any explicit font faces (must be none).

## 2. Layout constraints (size ladder)

- Capacity estimate: width per glyph 0.52 em (Latin) / 1.0 em (CJK), line height 1.2, paragraph spacing 0.3 em,
  default insets subtracted; indentation per level 0.6 em.
- Title ladder 44, 40, 36, 32, 30, 28, 26, 24, 22, 20 pt; body ladder 32, 28, 26, 24, 22, 20, 18, 16, 14 pt
  (level n is 2n pt smaller). The start is the inherited size (layout lstStyle, else master txStyles).
- Floor 14 pt for body text: below that the slide is flagged as overflow and the plan must be shortened; the
  tool never shrinks to unreadable sizes and never enables autofit-shrink.
- Text + figure slides use the two-content layout (left body, right area for the figure). Without one, the body
  is narrowed to 50 % (recorded override) and the figure placed on the right.

## 3. Figure adaptation

- Caption-anchored crops with PyMuPDF: the caption block (`Fig./Figure/Table/图/表 N`) is found; a region grows
  from the caption edge over vector drawings, images and (for figures) label text touching the artwork, and
  stops at running prose or a large gap; the neighbouring column's prose is clipped away. Figures prefer the
  region above the caption, tables the side with more tabular text. Rendered at 200 dpi.
- Caption on the page facing the artwork (common in journal layouts): when the caption page holds no artwork for a
  figure (empty, tiny or text-only region), the caption-less graphics block on the facing page is cropped instead
  (previous page first when the caption sits in the top half); the crop records `page` and `caption_page`.
- Each crop is listed with the text found inside it; identical regions or prose inside mark it `SUSPECT`.
  `page<N>` renders a whole paper page as an honest fallback.
- Captions: on a picture layout the caption goes into the layout's own caption placeholder; elsewhere a 12 pt
  italic line under the figure; paper captions use their first sentence or are cut at a word boundary.
- Crops: neighbouring-column prose is trimmed word by word (with the padding accounted for); running page numbers
  are not treated as figure labels. Table captions with Roman numerals are recognised.
- Superscripts: with PyMuPDF a raised digit after a digit is read as an exponent (`10^7`); a slide number equal to a
  flattened power (107) or "about 10N" is flagged.
- Citation check: slide text citing Fig./Table N while showing a different figure/table is an ERROR.
- Placement: contain-fit (scale = min(box_w / img_w, box_h / img_h)), centred, never stretched; aspect error is
  computed and must be < 1 %. With a picture placeholder the image is inserted into it (keeps inheritance) and
  its default crop-to-fill is reset. A caption line with the paper's figure number and page goes under it.

## 4. Evidence map and checks

- Every bullet may carry `@<paragraph id>` and a verbatim quote; quotes are matched after NFKC normalisation,
  de-hyphenation and whitespace removal; if found in another paragraph the id is corrected and marked.
- Numbers in a bullet must occur in the cited paragraph text (or anywhere in the source); misses are listed.
- Figure numbers mentioned in slide text must match the attached figure.
- Render checks on the exported PDF: page count = slide count, slide title found on its page, no text outside
  the page, embedded fonts (`pdffonts`) vs theme fonts with `fc-match` substitutes, one PNG preview per page.
- Talk time: per-slide `time:` or a duration split proportional to text length; compared with the workorder.

## 5. Limits

- The text-capacity estimate is approximate; the PDF render check catches text leaving the page, not text
  overlapping inside the page.
- Crops can fail on unusual layouts (figures without vector content, captions far from the artwork).
- LibreOffice renders, not PowerPoint; theme fonts not installed are substituted in the PDF (recorded).
- The agent may be text-only, so nothing visual is judged by the model; all visual
  properties are checked numerically.

## 6. Re-running

`python3 scripts/ppt.py init && python3 scripts/ppt.py build` with the same inputs and `/app/work/plan.md`
(copied to `/app/output/slide_plan.md`) reproduces the deck; `render_record.json` stores input hashes, tool
versions and the export result.
