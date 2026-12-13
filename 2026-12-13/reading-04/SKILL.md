---
name: multi-doc-compare
description: "Required for every 多文档比较与整合 case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. 多文档比较与整合 / multi-document comparison: one common-field matrix across papers, each cell with value, unit, context, source_document_id, paragraph_id and a script-verified quote; comparability gating per dimension; conflicts explained by cause; result.json + CSV/MD matrix + report."
---

# Multi-document comparison with verified cells

**Evidence for a comparison.** A signed numerical result must appear in the cited source wording with the same sign and compatible unit. Copy the part of the sentence or table row that binds the number to its arm, endpoint and time point. Record any table header or second needed condition as a separate located citation. A value in your own context or interpretation cannot confirm the measurement. Use `mdc_align.py` before synthesis: it lists cell-specific repairs and keeps conflicts, uncertain settings and unavailable observations distinct. Open `/app/work/evidence_review.json` for the exact disputed field, both locators where available, and its original quote. Fix transcription errors; retain real disagreements in the final matrix. A full match needs every required condition to be source-supported. Separately justified comparisons may describe specific arms or conditions and must name that narrower scope.

**Start here.** Read this whole file before any other tool call on the case, then follow its steps in order with the bundled scripts; do not hand-build the deliverables or write your own generator scripts.

What this adds over reading the papers and writing a table: one field dictionary taken from the work order and
applied to every document; every cell is anchored to `source_document_id` + `paragraph_id` with a verbatim quote that
a script checks (a quote that actually comes from another paper is caught as an attribution error); numbers of each
value are looked up in the cited paragraph; units and conditions travel with every value; a comparability verdict per
dimension (task, dataset/material, pollutant/target, metric, unit, conditions, budget) decides which documents may be
compared quantitatively, and the script refuses pooling across groups or units; every agreement/conflict claim names
its cause (sample, method, condition, metric, unit, ...) with evidence from both sides; off-topic documents, duplicate
versions, parse failures and unreported fields are recorded, never filled.

## Hard limits of this run

- 64 model requests, 900 s, 16,384 tokens per reply **including reasoning**. A reply that hits the cap ends the run.
  Keep every reply below ~6,000 tokens: think briefly, then write. Never write two work files in one reply.
- Tool output over 8 KB is cut to its first 4 KB + last 1 KB. The scripts below print less than that.
- Do not use subagents, web search or the network. Do not read the scripts' source. Do not open case.json, task.md or
  the corpus files directly unless a step says so; the prepared digests contain them with paragraph ids.
- Target: 20-35 requests and under 600 s. A valid draft `result.json` exists from step 1 on; each later step improves it.

SKILL_DIR = `/skills/weekly-skill` (read-only). Work in `/app/work`; deliverables go to `/app/output`.

## Steps

1. **Prepare (1 call).**
   `python3 /skills/weekly-skill/scripts/mdc_prepare.py --input /input --work /app/work --out /app/output`
   It finds case.json, the work order (`comparison-workorder.json` or similar) and every corpus document (JSON with
   paragraph ids, PDF, Markdown/TXT, DOCX), assigns each document its id (work order id > id inside the file > file
   stem) and keeps each paragraph's own id (`paragraph_id` from JSON or markers like `[P003]`; PDF `p<page>.<block>`;
   plain text `L<line>`). It prints the document table, the work order, the requested fields and dimensions, and
   warnings (off-topic, overlapping versions, parse failures, missing files, and arithmetic tensions: a stated
   difference that the same paper's own value pair does not reproduce), and writes a draft deliverable.
   If the work order was cut in the summary, `cat /app/work/workorder_digest.md`.
2. **Read every document (1 call each).** `cat /app/work/docs/<DOC>.digest.md` for each document id in the table
   (complete text when short; otherwise the key sentences: results, comparators/controls, limitations and
   conclusions, grouped by paragraph id, `...` marking omitted sentences of that paragraph). Then
   fill gaps with **one or two** searches over all documents at once, e.g.
   `python3 /skills/weekly-skill/scripts/mdc_find.py "yield|rate|wt%|mol%" --max 3` and
   `python3 /skills/weekly-skill/scripts/mdc_find.py --show D2:P006,D3:p4.2` to see a full paragraph.
   Never cite a paragraph you have not seen.
3. **Write `/app/work/plan.json` (1 reply).** Shape: `/app/work/plan.template.json`. `question` = the work order's
   question. `fields` = **every field the work order requests, with its id verbatim**, in its order; give each a
   `group` (object, data, method, condition, metric, result, conclusion, limitation), a one-line `definition` and the
   `rule` you will apply in every document (what counts, which value wins when a paper reports several, unit kept as
   reported). If the work order names no fields, use the eight in the template. Add a field for a group the work
   order leaves uncovered (for example `limitations`), and add up to three `condition` fields that decide
   comparability but are not requested (for example light intensity, water matrix, pre-equilibration, split, hardware);
   mark them `"added": true` in the field entry.
4. **Write one `/app/work/cells_<DOC>.json` per document (1 reply each; with more than 6 documents, two short
   documents per reply is fine).** A list with **one cell per field** of plan.json; shape in
   `/app/work/cells.template.json`:
   `{"field", "value", "unit", "context", "status", "pid", "quote", "note"}`.
   - `value` exactly as the paper reports it (original number and unit, no conversion); `unit` separate and only
     for numeric values (leave it empty for names, methods, conclusions); `context`
     carries what makes the value comparable: dataset/material/pollutant, key conditions, statistic (mean, n, SD),
     comparator or baseline. A value without its condition is not a comparable value.
   - `pid` = the paragraph id exactly as printed in the digest (`[pid|page|section]`, take only the part before the
     first `|`), `quote` = 6-25 consecutive words copied from that paragraph containing the value. Use `...` only to
     join two exact fragments of the same paragraph.
   - `status`: `reported`; `not_reported` (add `"searched": "regex"` you checked, e.g. `"limitation|drawback"`;
     for method/material/data fields first run `mdc_find.py "prepared|synthesi|fabricat|purchased|as received|
     deposit|calcin|trained|dataset" --doc DOC --max 6`, since preparation sentences often carry no numbers);
     `unclear` (value only in a figure, ambiguous wording, or the unit is missing in the paper: say why in `note`);
     `conflict_within_doc` (the paper contradicts itself without explaining why, e.g. abstract vs table: give `value`/`pid`/`quote` and
     `value2`/`pid2`/`quote2`, so both values show in the matrix; two statements that can both be true, e.g. "stable within 5 cycles" and "tested over
     20 cycles", are not a conflict: report one and explain in `note`; when the paper itself explains two values, e.g. a different fit window, subset
     or version, the cell is `reported` with the headline value and the other value plus the paper's explanation in
     `note`: an explained variant is not a conflict); `extraction_failed` (text unreadable); `not_applicable` (field does not apply to this study
     design; say why). Never fill a gap from general knowledge, and never copy a value from another document.
   - An off-topic or duplicate document still gets its real values (it is excluded later, in synthesis);
     use `not_applicable` only when the field truly cannot exist for that study.
   - Never state a condition the paper does not state: if it does not say the water is synthetic, the lamp of a
     secondary arm, the fit window or the sample size, the cell is `not_reported`, and `context` does not supply it.
   - Write only what the paper says. No supplier, instrument, model or method names from your own knowledge; the
     script rejects capitalised or alphanumeric terms that occur nowhere in the document. Your own reading goes in
     `note`. `limitations` includes every author statement of what was not measured, tested or determined (search
     `not (measured|tested|determined|examined|studied|assessed)|limitation|only`).
   - Every result cell names its within-paper comparator in `context` ("vs untreated control X %", "vs unmodified reference Y %",
     "vs baseline method Z") whenever the paper reports one; search `compared with|versus|control|bare|baseline`
     before writing that a paper has no control.
   - When the paper reports several values for a field, put the one under the work order's condition (or the
     headline/standard condition) in `value` and the range or the others in `note`.
5. **Align conditions (1 call):** `python3 /skills/weekly-skill/scripts/mdc_align.py` prints, from your cells,
   which documents share each object/method/condition value and ranks document pairs by aligned fields
   (CANDIDATE subsets). It compares headline cells only: also check secondary arms (a paper's control, or its
   result under another condition) against the other papers' conditions; such arm-level matches are often the
   only cross-paper comparison that is valid. Use it for the comparability `groups` and `comparable_subsets`; a pair is matched only on
   the fields it lists as equal, and a field one side does not report is never matched. If a value that should be
   equal shows as different only because of wording, fix the cell text and re-run.
6. **Write `/app/work/synthesis.json` (1 reply).** Shape: `/app/work/synthesis.template.json`.
   - `comparability`: one entry **per work-order dimension** (names verbatim; if none are given use task, dataset or
     material, target/pollutant, metric, unit, conditions, budget), each with the per-document `values`, a `verdict`
     (`comparable`, `partially_comparable`, `not_comparable`, `cannot_determine`), `groups` = lists of document ids
     (materials that occur in several papers are shared: say so)
     that share the same value, and a `reason`.
   - `comparable_subsets`: the document sets that agree on every dimension that matters for a metric, where each
     matched condition is **reported in every member** (cite the pids in `basis`); a condition one paper does not
     report (temperature, dose, time, batch...) makes the pair unmatched, not matched; only these may
     appear together in `quantitative` (values with their units; the script rejects mixed units or cross-group sets).
     A unit conversion is allowed only with an explicit formula and stated constants in `statement`, labelled derived.
   - `quantitative` must not be empty when any subset exists: one entry per comparable subset, plus within-document
     effects (`"scope": "within_document"`, e.g. `{"P1": "62.0 -> 70.4 % (+8.4)"}` for treated vs control in
     one paper). Never compute ratios or differences across documents that are in different groups.
   - `claims` (3-8): each a cross-document statement with `docs`, `relation` (`consistent`, `partially_consistent`,
     `conflicting`, `not_comparable`, `insufficient_evidence`), `strength` (firm/hedged per paper), `attribution` from
     {sample, dataset, material, pollutant, method, condition, metric, unit, budget, task, baseline, statistics, scale,
     unexplained}, `origin` (`author` when a paper states it, `comparer_inference` when you derive it; never credit
     your inference to a paper), an `explanation` that names the differing condition with both values (prefer a within-paper
     control, e.g. the same sample with and without the factor, over a cross-paper gap when one exists), and `evidence` with one
     anchored quote per document. Use `unexplained` honestly when no recorded difference explains a conflict.
   - Arms before papers: list each paper's arms (treated sample, its control/reference, results under a second
     condition). Match like with like across papers first (control vs control, same material vs same material, same
     stated condition); a treated arm of one paper against the control arm of another is not evidence for the
     treatment. A material that is the subject in one paper and the control in another is a shared anchor: say so.
   - A caveat, limitation or warning belongs only to the paper whose quote states it; never attribute one paper's
     caveat to another.
   - Relation discipline: `conflicting` only when the same quantity under comparable conditions points in opposite
     directions. When the papers differ in several conditions at once (scale, metric, sample size, dataset...), the result is
     a boundary condition: `not_comparable` or `partially_consistent`, and `summary` must say the same thing as the
     claims. Off-topic documents are not used as support in claims. Each claim is one plain, true sentence.
   - Scan each digest for values whose unit cannot belong to the quantity (decoy or garbled text); if any exist,
     record one `implausible_value` exception per document with example pids, even when you excluded them.
   - `exceptions` (only real ones; the `kind` must match what happened, e.g. `figure_only_value` only for a value
     that exists only in a figure; no "none" placeholder entries): every prepare warning must be answered here (off_topic: keep in the matrix, exclude from synthesis;
     duplicate_version: compare the versions, count the study once; parse_failure / missing_material /
     figure_only_value / unresolvable_conflict) with the action taken.
   - Recompute derived quantities when the paper gives the inputs (e.g. a ratio, a percent change, a difference
     between two reported arms) as `comparer_inference` quantitative entries, and report any tension with the stated
     value. Values with a unit impossible for the quantity (e.g. a melting point in mL) are `implausible_value`
     exceptions and never enter the matrix.
   - `answer` / `summary` (3-5 sentences, shown first in result.json; answer the work-order question directly, including "cannot be determined from
     comparable data" when that is the honest answer), `status` (`complete` when every document, field and dimension
     was handled and the question is answered, also when the answer is "not comparable"; `partial` only when a
     document, field or check could not be completed; `cannot_determine`), `status_reason` (never empty: what was answered and what could not be),
     `human_review` (what a person should check first). Optional `contract`: text for an output_contract key whose
     meaning the standard sections do not cover.
7. **Finalize (1 call):** `python3 /skills/weekly-skill/scripts/mdc_finalize.py`
   It verifies every quote, paragraph id, number and unit, adds missing cells as `not_extracted`, checks pooling and
   claims, and writes `/app/output/result.json` (all output_contract keys + case_id), `comparison_matrix.csv`,
   `comparison_matrix.md`, `report.md`, `field_dictionary.json`, `verification.json`. It prints the defects.
8. **Fix and re-run (1-3 rounds).** For each `error`, and for `support`, `subset`, `recompute` and `exception_doc` warnings: correct the cell in the cells file (re-copy the quote from the
   paragraph, fix the pid or the number, or downgrade to `unclear` with a note) using a small edit, then run step 7
   again. An `absence` error means your `searched` pattern hits paragraphs you did not account for: show them
   (`mdc_find.py --show DOC:pid`), then either extract the value or keep `not_reported` and write in `note` each
   hit pid and why it does not answer the field. Repaired paragraph ids are applied automatically. Stop when errors are 0 or after 3 rounds, and leave the
   remaining items as listed (the status becomes `partial` with the reason). Make the **last** run
   `python3 /skills/weekly-skill/scripts/mdc_finalize.py --render` (adds report.html and, when LibreOffice exists,
   report.pdf + a PNG preview; about 20 s). Then end with a 3-line summary.

## Rules that matter most

- Same field definitions for every document; the work order's field and dimension ids verbatim.
- A cell's value must come from the paragraph it cites in the document it names. Units, dataset/material, metric
  definition and comparator travel with the value. No silent unit conversion, no pooling of unlike datasets,
  pollutants, dyes, tasks or metrics; a non-comparable pair is reported as such, with the reason.
- Conclusion direction and strength as the authors state them (keep "may", "suggests"; do not turn a trend into a
  significant effect).
- Not reported, unclear and conflicting are different statuses; none of them is written as a fact.
- If a document is off-topic, a duplicate version, unreadable or missing, say so in `exceptions` and keep going with
  the others; a partial result that names its limits beats a complete-looking one that hides them.

## Files

- `scripts/mdc_prepare.py` (inventory, anchors, digests, draft), `scripts/mdc_find.py` (search/show across documents),
  `scripts/mdc_align.py` (condition alignment), `scripts/mdc_finalize.py` (verification + deliverables), `scripts/mdc_lib.py` (loaders; PyMuPDF if present, else
  poppler `pdftotext`, else tesseract OCR on the first pages).
- `templates/plan.template.json`, `templates/cells.template.json`, `templates/synthesis.template.json`.
- `README.md`: standalone usage, field dictionary, exception handling, limits, minimal example
  (`examples/minimal/`, synthetic and labelled as an example).
