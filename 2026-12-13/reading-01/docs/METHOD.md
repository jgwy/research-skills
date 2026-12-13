# Method, validation and limits

## Pipeline (scripts/docparse.py)

1. **Text lines** (`pdflines.py`). PyMuPDF `rawdict` gives characters with font, size, flags and baseline. Spans are
   split at character gaps wider than max(9 pt, 1.2 x font size), because one span can cross a column gutter. A line's
   base size is the largest size holding >= 25 % of its characters; smaller spans raised/lowered from the baseline
   become `^{}`/`_{}`. Ligatures are expanded; Symbol-font Latin letters become Greek; MathPi-style operator glyphs
   are remapped. Fallbacks: pdfplumber characters, poppler `-bbox-layout` words.
2. **OCR** when a page has < 80 characters, > 5 % unmapped glyphs, or is a full-page image with little text:
   300-dpi render, grayscale + autocontrast + sharpen, tesseract `--psm 1` TSV, words grouped by tesseract line and
   re-split at column gutters, per-line confidence; lines with conf < 45 (or < 70 and < 6 characters, or tall
   rotated boxes) are logged as OCR noise instead of body text.
3. **Headers/footers**: lines in the top/bottom 10 % whose digit-normalised text repeats on >= 30 % of pages, page
   numbers (`3`, `3 / 15`, `Page 3`), and repeated DOI/copyright footers.
4. **Columns**: candidate gutter x positions are scored by how many lines cross them; only crossing lines that are
   interleaved with text on both sides (within 3 line heights) veto a gutter, so full-width titles, abstracts and
   figures do not hide a two-column body. Narrow lines (< 60 % of the text width) are used when available; a
   three-column search runs when two columns fail. Columns are recomputed after table cells and figure text are
   removed (they fake extra columns). An asymmetric pair (narrow column < 60 % of the wide one) marks the narrow
   column as a sidebar (journal metadata margin).
5. **Reading order** (XY-cut bands): lines that span the gutter cut the page into horizontal bands; inside a band
   the columns are read left to right, each top to bottom.
6. **Tables** (`tables.py`): every caption line `Table N` / `Table A1` / `表 N` (bold, or followed by punctuation)
   anchors a region: below the caption from the first horizontal rule to the end of the rule run (stopping at body
   paragraphs), above it when the caption sits under the table, or the aligned lines below it when there are no
   rules. Two grids are built and the one whose cells cover most region words wins: PyMuPDF's ruled grid (merged
   cells as `None`) and an alignment builder (phrases from word gaps; column separators where < 12 % of rows have
   ink; rows from horizontal rules when rules separate rows, otherwise baselines with wrapped-line merging;
   spanning phrases recorded as `colspan`; header rows = rows above the first inner rule or with spanning cells).
   Small-font lines under the table are its notes. A captionless ruled region at the top of the next page, with no
   text above it and the same column count, is merged as a continuation (`cross_page`).
7. **Figures**: embedded images (1-50 % of the page) and clusters of >= 4 vector rectangles; short or small-font text
   inside them is figure text (kept out of the body; this is why pages with charts show coverage < 100 %).
   Captions `Fig./Figure N` (styled, or followed by punctuation) are linked to the nearest graphic region.
8. **Equations**: zones seeded by a right-side `(n)` or a math-font line, grown over adjacent non-paragraph lines;
   stacked lines become `(numerator)/(denominator)`; the number is stored separately. On text-layer PDFs
   (`scripts/eqspan.py`) each zone is then rebuilt from glyph positions: equation numbers split a zone that holds
   several equations (band boundary = midpoint between number centres); big operators from math-extension fonts
   (CMEX/MTEX `X`/`P` = sum, `Q`/`Y` = product, `R`/`Z` = integral) take their limits from the small glyphs directly
   above/below; accents become combining marks on their letter; remaining small glyphs become sub/superscripts by
   vertical centre; base-size glyphs above and below the base line become a fraction. The rebuild replaces the
   line form only if every glyph in the zone was placed; the line form is kept as `linear_lines`. An unnumbered
   zone that is prose (URL, or >= 6 long words and no relation sign) is returned to the body text.
9. **Blocks and roles**: lines become paragraphs by column, spacing, size and first-line indent; headings by
   size/bold/numbering/known names (run-in bold labels and lines continuing a sentence are excluded); levels from
   numbering depth (`2.1.3` -> 3) or from heading-size rank; title = largest page-1 text (multi-line merged);
   authors/affiliations between title and abstract; structured abstracts (Background/Methods/...) are kept
   together; footnotes = small text at the page bottom; references = blocks after the References heading, split by
   numbering or hanging indent.
10. **Logical reading layer** (`scripts/logical.py`, 1.3.0): (a) line-end hyphens re-decided from the document's
    own vocabulary (words printed unbroken vs hyphenated mid-line elsewhere in the same PDF); (b) URLs whose text
    form differs from a PDF link target only by whitespace or a removed hyphen are restored to the target; (c) a
    one-line DOI printed under a caption becomes a `caption_id`; (d) a paragraph ending without terminal
    punctuation is linked to a paragraph starting in lower case (or with a digit/bracket) when the break between
    them is a page break, a left-to-right column break (last text block of one column -> first of the next), or a
    figure/table/footnote inserted in between. Physical blocks keep their ids and bboxes; the link is in `para`,
    `continues`, `continued_by`, and parsed.md renders the logical paragraph once.
11. **Coverage check**: poppler `pdftotext -raw` of each page is reduced to letters/digits and cut into 10-character
    shingles; coverage = share of its shingles found in our page text. Independent of order, spacing and
    hyphenation, so it measures dropped or garbled text only.

## Validation [measured with PyMuPDF 1.27.2]

Also run on a set of two-column and single-column CC BY journal PDFs and a rasterised scan (per-document figures not
reproduced here); text coverage stayed above 0.98 on every text-layer PDF.

| document (CC BY 4.0) | layout | pages | parse s | coverage mean | tables | notes |
|---|---|---|---|---|---|---|
| synthetic known-truth paper (`selftest.py`) | 2-col + table + equation | 2 | <1 | - | exact cells | 16/16 checks incl. OCR route |

## Self-checks written into every deliverable (1.5.0)

`docparse.layout_checks` runs on the finished parse: (1) interleaved columns - three or more consecutive one-line,
unfinished paragraph blocks on a page that alternate between x positions; (2) table cells whose () / [] do not
balance; (3) numbered equations with duplicate numbers or gaps. Results go to `structure.json` (`layout_checks`)
and `result.json` (`documents[].quality.self_checks`); failures become `needs_human_review` uncertainties.

## Limits

- Equations: symbols come from the text layer; large operators with limits, accents, scripts and simple
  fractions are rebuilt from glyph positions; matrices, cases braces and nested fractions are linearised
  approximately and flagged. Some TeX math fonts map Greek capitals to digits (Copernicus: Delta -> "1"); the rebuild
  flags "1" before a variable but cannot prove the glyph. Fonts without Unicode maps can
  leave placeholders; such pages go to OCR, which does not read mathematics well.
- Tables: a first-column group label over several sub-rows (label on the first sub-row, blank below) is
  repeated in each sub-row and recorded as `rowspan` (HTML export uses rowspan); a wrapped label ("Sample" /
  "preparation method") is rejoined. Borderless tables with ragged columns, values vertically centred across rows and
  tables rotated 90 degrees may be mis-gridded; `token_coverage` and warnings say when to check.
- OCR: needs tesseract; no layout model; superscript affiliation markers and italics are lost; low-contrast scans
  degrade. Language packs eng + chi_sim are used when present.
- Reading order assumes Manhattan layouts (columns + full-width bands); wrap-around text and multi-article pages
  are not handled.
- Figure content (axes, data) is not read; only position, caption and graphic region.
