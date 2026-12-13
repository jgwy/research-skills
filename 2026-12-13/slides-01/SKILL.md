---
name: paper-to-academic-slides
description: "Use for 论文转学术 PPT or a paper-to-slides case with a full paper, an academic presentation request and a master template. Read this file, inspect the source and build the native deck with its real notes, speaker evidence, charts, workbook, source table, PDF and page-level records."
---

# A talk that can be checked against the paper

Start with the work order. Preserve its audience, language, duration, page budget, source limits, requested filenames, visual requirements and actual master. Work offline in `/app/work`, delivering the requested files to `/app/output`. The installed tools are in `/skills/weekly-skill/scripts`. The same commands accept other local roots through `SLIDE_WORK`, `SLIDE_OUT` and an explicit case path.

## 1. Inspect

    python3 /skills/weekly-skill/scripts/inspect_case.py /input/case.json

Read the full case and any separate work order. Read `/app/work/paper/digest.md` in short sections and consult `/app/work/paper/pages.txt` at the stated pages for the actual method, evidence and caveat. For charts and tables, read the relevant extracted CSV under `/app/work/paper/tables` when available. The page text records extraction order. Verify the row and column assignments from the printed table when cells span rows. The figure inventory lists caption labels and crop paths. A page guess without matching artwork requires review. Do not use the image viewer in a text-only environment.

## 2. Write one slide plan

Use UTF-8 JSON at `/app/work/plan.json`. Start with the paper's question and one-line answer. Follow the experimental comparison, the strongest positive and negative evidence, and the boundary of the conclusion. Adapt this order to the audience and requested slide count. Each slide should make one independently defensible claim. Keep details needed only for discussion in the notes. Use the original units, conditions, uncertainty and denominators. A method diagram describes a process. A measured result needs its own evidence. Distinguish proposals from measured results, descriptive contrasts from statistical inference, and differences between summaries from paired differences. Preserve negative results.

Plan fields: `template` (input path), `output` (the exact requested PPTX filename), optional `pdf` (requested PDF filename when its stem differs), `target_slides`, `min_font_pt`, `language`, `duration_min`, `audience`, `storyline` (list), `uncertainty` (list), and `slides` (list). Use the supplied layout names when assigned. Each slide needs `role`, `title`, `claim`, `sources` (list with a page and section, figure or table), `notes` (speaker prose) and optional `bullets`, `minutes`, or `subtitle`. The title should state a finding or a question the slide answers. Use the notes to explain the meaning, mention its actual source and make the transition to the next point; do not recite the projected text. For translated material provide `quotes` containing short verbatim passages with their page numbers. For derived results give the operands and method in `derived_numbers`. Specific extra result fields can be supplied in top-level `case_fields`, using the exact case types and source locators.

Choose one visual for a page:

- **Original image.** `"figure":{"label":"Fig. N","page":P,"caption":"...","schematic":true}` resolves a unique digest crop. Use its literal label. Use `arrangement: "figure-top"` with at most one short bullet for wide diagrams. A tall panel generally fits best beside a short text column. Keep the whole figure and caption legible. Use the supplied original when redrawing is disallowed. A missing chart or partial table is a reason to cite the text, recover the missing source, or disclose the limitation.
- **Editable chart.** Set `chart` with `type` (`column`, `bar` or `line`), `unit` (quantity and units for the value axis), `label`, `page`, and optionally `source`. Choose one source: a verified extracted table label and no extra data, a `csv` path, or a `header` plus `rows` matrix. The first column names the unique categories; all other columns are named numeric series. Preserve the given order, signed values and empty readings. When a printed table has several header lines, declare `header_rows` for an extracted CSV and verify its final leaf labels. Put the common units on the axis. For a transcription with flattened headings use `source_header_rows` for the comparison with the original grid. This produces a real PowerPoint chart, its editable Excel data and a cited CSV, all in the first build. Choose a line only for a meaningful ordered domain. Distinct X coordinates and error bars require a specialized chart; prefer an accurate table if the user permits one.
- **Native table.** Set `table` with `label`, `source`, a short `caption`, and either `header` and `rows` for exact printed strings, a CSV path, or a reliably extracted table label. Keep compact tables editable. Keep table titles and source references separate from cell values. Combine dense result rows only when the aggregation has scientific justification.

See `templates/plan_schema.md` only for extra controls. For long talks write the plan incrementally in short sections. Keep the first build early; each reply has a 16,384-token budget including reasoning.

## 3. Deliver once and check meaning

    python3 /skills/weekly-skill/scripts/compose.py /app/work/plan.json --case /input/case.json

The builder carries the exact missing source anchors into the speaker notes so the notes remain traceable when exported. For an embedded figure matched by native bounds it retains the complete light-toned panel. One command saves native slides and a provisional record, renders the requested PDF, reopens native text and notes, matches statements to cited paper sentences and writes result.json, the evidence map, CSV data, outline and render record. Inspect its short summary and the actual outputs. Compare the key claims against the cited sentences: direction, setting, uncertainty, unit, study population and explicit conditions. The sentence match is a locator. For any material mismatch fix the named plan fields and rerun the same command once. If the supplied contract needs a different result field shape, reconcile it with the generated records. When a source or renderer cannot be recovered, record partial status and the specific unresolved item.

Finish when the native document, preview and science records satisfy the request. Avoid writing custom generators or duplicating export and verification work. No network, package installation or child agents are needed. The optional legacy tools support other layouts and offline fallbacks as described in README.md.
