# Change log

Every version keeps the selftest passing (`scripts/selftest.py`, synthetic known-truth paper) and is checked for
unintended changes on the open-access PDFs parsed with the previous version (tables, sections, references).

## Validation and limits

- Validated by parsing born-digital open-access journal PDFs with one- and two-column layouts from several
  publishers and a rasterised scan, plus the synthetic paper; validated end to end on one native-text PDF.
- These checks cover the layouts that were tried. They do not prove the parse of an unseen layout: the per-table
  `token_coverage`, the page coverage against poppler and the layout self-checks say where to look.

## Status contract (1.1)

- A case may name successful completion `success`, `completed`, `complete`, `ok`, or `answered`. Internal parsing
  state is retained separately and used for the explanatory reason; the exported state follows a recognized
  contract enum. Earlier code changed `answered` to the first contract enum before indexing a dictionary that
  only contained `answered`, causing a KeyError for a `success` enum.
- Status contracts may be a pipe-separated string, a list, or an object with an enum list.
- Named result/evidence/uncertainty/quality fields are populated with their corresponding substantive records.
  An unrecognized field is reported explicitly as needing mapping, with the available canonical result location.

## 1.6.0: publisher Greek fonts, equation numbers beside display math, table ends

- Upper-case Greek in Symbol/PI fonts was shifted by one letter (the Symbol map lacked 'V' = final sigma). PI_chars
  fonts differ from Symbol for y (theta), o (omega) and Z (eta).
- A one-column page with several right-aligned equation numbers was split into two "columns" (formulas | numbers).
  A column made only of equation numbers and math fragments is no longer a text column (2- and 3-column checks).
- Sentence lead-ins before a formula ("given by", "expressed as") no longer enter the display-equation zone.
- "x(3)" inside a formula was taken as the equation tag (3); a tag must now stand apart at the right end of its band.
- A fraction rule over a short denominator was read as an overbar (letter + macron, and the Greek remap skipped).
- cmex10 big delimiters ('"' '#' = big brackets, '(' ')' = big braces, small sizes 0x00-0x1b) are decoded.
- A table with one rule under its header ran down into the page footer. The region now stops at a DOI identifier line
  and at header/footer lines.
- Zero-width duplicate glyphs (word-processor math export) are dropped.
- Section heads set at body size (Roman-numeral small caps; italic lettered subsection heads) are now headings.
- When the glyph rebuild finds a right-end equation tag that the line pass missed, the equation takes that number.
- Two full text lines facing each other across a narrow column gutter are no longer merged. Rotated side labels in
  the margin no longer cut a two-column page into bands.

## 1.5.0: reading order beside a figure, wrapped table cells, equation lines, self-checks

- A page whose left column holds only a figure and its caption was read as one column. The gutter is now accepted
  when no line crosses it and both sides hold column-width text, even if one side has few lines.
- A wrapped cell line printed under the neighbouring column is moved back when that balances the parentheses of both
  cells; the table records a warning.
- Each numbered equation has its own line in parsed.md, the number once, and an `Eq(n)` anchor.
- Deterministic self-checks in structure.json (`layout_checks`) and result.json (`quality.self_checks`):
  interleaved one-line blocks, table cells with unbalanced brackets, equation-number duplicates/gaps. A failed
  check becomes a `needs_human_review` uncertainty. Each check was verified to fire on a 1.4.0 parse with the defect
  and to pass after the fix.

## 1.4.0: publisher math fonts, shaded tables, author markers

- Math fonts without a Unicode map are decoded by family (`pdflines.remap_math_text`): TeX math italic, TeX math
  symbols, math extension (brace pieces kept as one '{'), Greek pi fonts, unnamed publisher fonts; undecoded control
  codes are shown as U+FFFD instead of being dropped.
- Equation numbers set as three glyph runs '(' '1' ')' are recognised, so stacked equations in one zone are
  split and rebuilt one by one. A brace system of equations is written `{ row ; row ; row`.
- A prose line right after a displayed equation (indented paragraph start) no longer joins the equation block.
- A table whose rules continue down the page stops at the body text of the narrower text column or at the
  publisher's table DOI line.
- Wide header phrases that cross a gap midpoint no longer create fake column spans; wrapped first-column labels
  (a unit line under the label) rejoin their row label.
- Author markers: ORCID icon text removed, a marker set apart after the icon attached to the last author, narrow
  no-break spaces normalised. The prefilled metadata item lists every affiliation, the figure item lists each
  caption; report.md lists affiliations and deliverable paths.

## 1.3.0: logical reading layer (`scripts/logical.py`)

- Continuations: a paragraph block ending mid-sentence is linked to the block that continues it after a page break,
  a left-to-right column break, or a figure/table/footnote placed inside it. Blocks get `para`, `continues`,
  `continued_by`; parsed.md renders the paragraph once with all anchors; result.json lists the joins and claims.
- Line-end hyphens are decided by the document's own vocabulary (join when the unbroken word is printed elsewhere and
  the hyphenated form never is; keep when only the hyphenated form is printed elsewhere).
- URLs restored from the PDF's link annotations (URI targets); "https: //" collapsed.
- A DOI line printed under a figure/table caption is a caption identifier, not body text.

## 1.2.0

- Drawn overbars (short vector line above one letter) restored as U+0304 on that letter, in body text and equations.
- Finalize: a quote that matches only the rebuilt equation form is labelled `matches_rebuilt_equation`, not `exact`.
- Tables: header_rows = 0 when row 1 is data (citation or sentence-like cell); Markdown gets an empty header line.
- Table notes: wrapped note lines joined into one note; abstract parts joined with de-hyphenation across column breaks.

## 1.1.0

- `scripts/eqspan.py` rebuilds each numbered equation from glyph positions (limits, accents, scripts, fractions) and
  splits zones by equation number.
- Sub-rows with a blank first cell are separate rows that inherit the label (`rowspan` recorded); wrapped labels rejoin.
- Author continuation blocks are merged into the author list instead of being read as a heading.
- Prose zones without an equation number go back to the body.
- Unmapped OML glyphs (U+FFFD in the PyMuPDF text trace) shown as digits 0-10 are restored to Γ Δ Θ Λ Ξ Π Σ Υ Φ Ψ Ω in
  body text and equations.
- Multi-level numbered lines in a sans font at body size count as headings.
- A prose line swept into an equation zone is kept as text before the formula instead of inside it.
