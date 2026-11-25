# template-fit (fmtkit 1.6.3)

Agent Skill for academic format and template adaptation: a manuscript is re-typeset into a target journal or
thesis template (or a written set of format rules) and every format requirement is checked on the compiled PDF,
with a proof that the content was not changed.

## Supported inputs (auto-detected by `fmtkit intake`)

| role | formats |
|---|---|
| manuscript | LaTeX (`.tex` with `\begin{document}`), paragraph-level `material.json` (`paragraphs[]` with `paragraph_id, section, type, text`; types title/authors/heading/text/caption/figure/table/equation/footnote/reference), `.docx` / `.md` (via pandoc), PDF only (layout-aware extraction, see below) |
| template | LaTeX template `.tex` (+ `.cls/.sty/.bst`), Word `.docx/.dotx` (page, margins, columns, Normal/Heading styles read from the XML) |
| requirements | Chinese or English. JSON (any nesting; keys mapped to canonical items), Markdown / text guides (rules parsed line by line, supplement/override sections detected), PDF guides (pdftotext) |
| fonts | `.ttf/.otf` files supplied with the case (registered with fontspec by path when fontconfig does not know them) |

PDF-only manuscripts (`scripts/fk_pdfsrc.py`, poppler only): running heads/feet and page numbers removed, TOC
pages skipped, two-column pages read column by column, headings from their numbers, captions (`Figure N`,
`Fig. N-M`, `Table N.M`, `图/表 N`), table bodies rebuilt cell by cell from the column layout, numbered display
equations rebuilt from the layout text, footnotes re-attached to the paragraph carrying their marker, the PDF's
own raster images placed in their figures. Rebuilt tables and equations are flagged `RECONSTRUCTED` for a check
against the named PDF page; vector-only figures stay as visible placeholders. Limits: scanned PDFs (no text
layer), sub/superscripts (flattened in PDF text), tables without column gaps.

## Usage

```
K=python3 scripts/fmtkit.py          # env FMT_INPUT (case.json or dir), FMT_OUT (/app/output), FMT_WORK (/app/work)
$K intake                            # spec with sources, conflicts, inventory, decisions.json, early result.json
$K scaffold                          # only for material.json / docx / md manuscripts
$K build                             # assemble + compile + measure + fidelity
$K build --no-assemble               # recompile a hand-edited output .tex
$K wordfit                           # Word manuscript + Word template: restyle in Word (keeps every unit)
$K finalize                          # result.json, DELIVERY.md, checklist.md, format_spec.json, changes.diff, build.sh, previews
```

Outputs in `/app/output`: `<name>_formatted.tex` (editable), `<name>_formatted.pdf`, `preview-*.png`,
`checklist.md` (item | required | source | measured | status), `evidence_map.json` (per requirement and per content unit), `format_spec.json` (resolved spec + conflicts),
`changes.diff` (source -> output), `DELIVERY.md` (human-readable report), `build.sh`, `result.json`.

## Dependencies

Python >= 3.8 stdlib. Optional: PyMuPDF (`fitz`) for span-level PDF measurement (fallback: poppler
`pdftotext -bbox-layout`, `pdffonts`, `pdfinfo`); TeX Live with xelatex (fontspec) or pdflatex; pandoc for Word/Markdown
manuscripts; `fc-list` for font discovery; `pdftoppm` for previews. Every external call has a timeout below 60 s.

## Self-check

`sh tests/selftest.sh` runs the minimal example end to end and asserts the contract keys, fidelity and author truncation.


`K build` prints `FAIL` for any unmet measured item and a fidelity line (word ratio, text edits, unit count
differences, numbers missing in output source and in the PDF). `K finalize` sets `status` to `complete` only
when the PDF compiled cleanly and no checklist item failed.

## Limits

- Reference restyling covers journal-article entries in the common Vancouver / Elsevier / APA shapes; books,
  reports and theses are kept verbatim and listed when the style would need a change.
- Line spacing is compared as baseline pitch / font size against LaTeX's 1.2 single spacing; Word "multiple"
  spacing maps onto `\setstretch`, which is stated in the checklist.
- Measured margins use outermost glyph edges (a few tenths of a mm inside the geometry); a short last page makes
  the bottom check one-sided.
- Equations given only as flattened text are rebuilt and flagged for human confirmation.
- A Word deliverable is produced by pandoc with the template as reference document; complex Word features
  (fields, tracked changes) are preserved only as far as pandoc preserves them and are reported by count.

## Maintenance

Version 1.6.3 (2026-11). 1.6.3: ALL-CAPS headings are set in sentence case when a requirement or template asks for
sentence case (words that appear in capitals in the body are kept as acronyms) and the change is listed; affiliation
lines split from the author block keep their line breaks. 1.6.2: the decided body size is applied to the template's class option (10/11/12pt);
an author block written as `names \\ affiliation \\ contact` is split so the affiliations fill the template slot
(no false "not in the manuscript" placeholder); the manuscript's keywords are kept after the abstract when the
template front block has no keyword slot (they were dropped before). Extraction rules live in `scripts/fk_spec.py` (`from_text_line`, `from_json_file`,
`from_tex_template`, `from_docx`); add a pattern there and a line to `references/method.md`.
