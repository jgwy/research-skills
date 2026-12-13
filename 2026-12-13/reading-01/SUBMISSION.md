# Finding a measurement across a continued table

## Research task

A reader needs a measurement reported partway through a long table. A continuous grid may occupy several physical pages and repeat its header. A value is useful only with the correct specimen, units and page. Empty cells must stay empty.

## Method and use

Start with SKILL.md and the actual PDF. Run the preparation, retrieval and finalization commands described there. The parser links adjacent continuations using the printed table identity and compatible repeated headings. The output retains the page and original row location under the merged table. Use the source-row identifier when a final claim points to a later fragment. If a header changes, inspect that fragment separately.

## Observed results

A 24-page, two-column instrument appendix contained five observations per page. The earlier reader recovered only the first five. The revised workflow recovered 120 observations and all 120 intentionally empty cells. A result from page 23 retained the correct physical row even after joining the table. A separate blind reading found that the earlier reader mixed a margin note into the main text and mistook a footer for a footnote. The updated parser and an unassisted reader both recovered the intended text order. A changed table schema, an illegible scan or a continuation with no identifying caption still requires inspection.
