# Reviewer checklist for a generated academic deck (for a human re-checking the output)

The scripts check most of these automatically (`check_report.json`); this list is the manual pass.

1. Storyline: slide order follows the paper's contribution (problem -> idea -> evidence -> meaning -> limits),
   not its section order; every abstract/conclusion claim appears on some slide (`outline.md` coverage list).
2. Numbers: open the cited page for 10 numbers; each matches the paper, keeps its unit, condition (dataset,
   split, metric) and any qualifier the paper attaches to it.
3. Figures and tables: each label matches what is shown; schematics are marked; a figure backs its slide title.
4. Traceability: every content slide has a source line; `evidence_map.csv` lists figure/table/section/page.
5. Notes: every slide has notes that add a transition, a caveat and an answer to a likely question.
6. Template: master, layouts, footer and theme fonts kept; no text below the case's minimum size; nothing
   overflows in `presentation.pdf` / `preview/*.png`.
7. Records: `result.json` has every contract key, an honest status, exceptions and uncertainty; the render
   record names substituted fonts; `change_log.md` lists each rebuild.
