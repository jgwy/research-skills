# How each item is extracted and measured

| item | extracted from | measured on | tolerance / rule |
|---|---|---|---|
| paper | `\documentclass` options, geometry, JSON `paper`, text "A4" | PDF page box | +-2 mm |
| columns | `twocolumn`, JSON `columns`, text "two-column" | x-clusters of long body lines | equal |
| margins | geometry `top/bottom/left/right/margin`, JSON `margins`, text "top 28 mm" | extent of all non-header/footer text lines | +-3 mm (glyph edges); bottom one-sided |
| column gap | geometry `columnsep`, JSON | (not measured separately) | - |
| body font | `\setmainfont`, `times/mathptmx`, docx `rFonts`, text | PDF font table + dominant span font | family name match |
| body size | class option `10pt`, JSON `size_pt`, docx `w:sz`, text "9.5 pt" | dominant span size by characters | +-0.35 pt |
| line spacing | `\linespread`, `\setstretch`, setspace macros, JSON, text "line spacing 1.15" | most common baseline pitch / size | +-12 % of 1.2 x value |
| headings | `\titleformat`, `secnumdepth`, JSON numbering | unstarred headings in source + bold numbered lines in PDF | present |
| captions | `\captionsetup[table]{position=..}`, template example floats, JSON, text "caption above" | caption order inside each float of the output | every float |
| table rules | booktabs in template, "three-line" text | no `|` in tabular spec, booktabs rules | every table |
| references | template example `\bibitem` -> field pattern; "a maximum of four authors per entry, et al. beyond that"; "order of citation" | authors per entry (pattern-aware parse), bibitem order vs first `\cite` | every entry |
| header / footer | `\fancyhead/\fancyfoot`, JSON, text | repeated lines in the top/bottom 12 % of pages | present |
| TOC | `\tableofcontents`, "table of contents ... required" | "Contents" heading in PDF text | present |
| fonts embedded | "fonts embedded" text / JSON | PDF font dictionaries | all embedded |
| unresolved refs | - | `??` and `[?]` in PDF text | zero |

Conflicts: candidates for the same item with different values are reported with every source. Precedence for the
automatic choice: case instruction > supplement/override section > requirement document > template file > class
default. The agent confirms or changes the choice in `decisions.json` (`reasons`).

Content fidelity: inventory of source vs output (headings, figures, tables, equations, footnotes, citation calls,
distinct keys, bibliography entries, labels, cross references, graphics), equality of equation bodies, captions
and footnote texts, word-level diff of the body (floats and front matter compared as units), multiset of numbers,
and presence of every source number in the PDF text.

PDF-only manuscripts add an end-to-end check that does not depend on the extraction: `pdf_source_coverage`
compares the source PDF's own text (running heads, page numbers and TOC removed) with the delivered PDF's text,
as a word multiset (coverage share) and a number multiset (absent numbers listed). Figure, table, equation and
section numbers and reference labels are excluded because the template renumbers them. Status `pass` when no
number is absent and coverage >= 0.985, otherwise `check` (never `FAIL`); typical legitimate causes are author lists truncated by the
style rule and superscripts flattened in the source text.
