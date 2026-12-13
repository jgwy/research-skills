# multi-doc-compare 1.8.0: usage, method, field dictionary, limits

Purpose: compare several papers on one research question with one set of field definitions, keep every value tied
to its source paragraph, decide what is comparable before comparing numbers, and explain agreement and conflict by
cause. Works on 2-15 documents; tested on synthetic corpora of 3-5 documents in JSON, Markdown, PDF and mixed form.

## Requirements

- Python 3.8+ standard library. Optional: PyMuPDF (`fitz`) for PDF blocks with font sizes; otherwise poppler
  `pdftotext`; for scanned PDFs tesseract + `pdftoppm` (first 12 pages, 40 s budget). No network.
- Inputs: a folder with `case.json` (`case_id`, `output_contract`), a work order (`*workorder*.json`: question,
  documents with `source_document_id` + file, fields, comparability dimensions) and the corpus files. Without a work
  order the document ids are the file stems and the eight core fields below are used.

## Pipeline

| step | tool | output |
|---|---|---|
| 1 inventory + anchors | `scripts/mdc_prepare.py --input DIR --work W --out O` | `W/corpus.json`, `W/docs/<DOC>.{units.json,digest.md,full.md}`, draft `O/result.json` |
| 2 targeted reading | `scripts/mdc_find.py "regex" [--doc D] [--max N]`, `--show D:pid,...`, `--numbers D` | per-document hits with anchors |
| 3 field plan | agent writes `W/plan.json` | field dictionary (id, group, definition, rule) |
| 4 cells | agent writes `W/cells_<DOC>.json` | one cell per document x field |
| 4b alignment | `scripts/mdc_align.py --work W --out O` | `W/alignment.json`, `O/alignment.md`: shared condition values, pair ranking, candidate subsets |
| 5 synthesis | agent writes `W/synthesis.json` | comparability, subsets, quantitative, claims, exceptions |
| 6 verify + render | `scripts/mdc_finalize.py --work W --out O --input DIR` | `result.json`, `comparison_matrix.csv/.md`, `report.md`, `field_dictionary.json`, `verification.json` |

Anchors: the source's own paragraph id when it has one (JSON `paragraph_id`/`id`; Markdown markers `[P003]`,
`<!-- P003 -->`, `{#P003}`, `**P003**`, `P003:`), PDF `p<page>.<block>` (headers/footers removed, two-column order),
DOCX `para<n>`, plain text `L<line>`. When a document exists as JSON and PDF, JSON ids win and pages are mapped.

## Core field dictionary (used when the work order names no fields; work-order fields always win)

| field_id | group | definition | extraction rule |
|---|---|---|---|
| research_object | object | system, material, organism, model or population studied | name as the paper names it |
| data_source | data | dataset / sample / material batch with version, size, split | keep version and size with the name |
| method | method | method or treatment and its baseline/control | "method; vs baseline" |
| conditions | condition | conditions that change the result (dose, pH, temperature, time, budget, hardware) | key=value with units |
| metric | metric | metric name, definition, statistic | as defined in the paper, never renamed |
| main_result | result | headline value + unit + condition + comparator | one value; others in note |
| conclusion | conclusion | authors' conclusion: direction and strength | keep hedges |
| limitations | limitation | limitations stated by the authors | not_reported if none stated |

Cell statuses: `reported`, `not_reported` (with the search pattern used), `unclear` (figure-only, ambiguous),
`conflict_within_doc` (two anchors), `extraction_failed`, `not_applicable`, and `not_extracted` (added by the script
when the comparer wrote no cell). Claim relations: `consistent`, `partially_consistent`, `conflicting`,
`not_comparable`, `insufficient_evidence`; attribution from sample, dataset, material, pollutant, method,
condition, metric, unit, budget, task, baseline, statistics, scale, unexplained.

## What the verifier checks (mdc_finalize.py)

- anchor: paragraph exists in the named document and the quote is a verbatim substring (NFKC, whitespace, quotes,
  dashes normalised; `...` joins fragments). Quote in another paragraph of the same document: id repaired and
  logged. Quote found only in another document: attribution error.
- value: each number of a value occurs in the cited paragraph (or in the cell's own context).
- unit: numeric values carry a unit; a unit missing from the paragraph is noted.
- coverage: document x field grid complete; every work-order dimension has a comparability entry.
- absence: `not_reported` cells with a pattern are re-searched; hits are listed for confirmation.
- pooling: a quantitative entry may only join documents of one comparability group per dimension, in one unit.
- claims: >= 2 documents with verified anchors; conflicts need an attribution.
Errors downgrade the status to `partial` with the reason; the run never claims completeness it did not verify.

## Exception handling

| situation | detection | handling |
|---|---|---|
| PDF without text layer / unreadable file | prepare: chars per page, parse error | OCR first pages; else `extraction_failed` cells, `exceptions` entry |
| figure-only value | comparer | `unclear` + note; never estimated from the image |
| off-topic document | prepare: topic-term hits far below median | kept in matrix, excluded from synthesis, `exceptions` |
| same study in two versions | prepare: >50% shared 5-word sequences | compared as versions, counted once |
| listed document missing | prepare: work order id without file | `missing_material`, status partial |
| self-contradicting paper | comparer | `conflict_within_doc` with both anchors |
| conflict with no recorded cause | comparer | relation `conflicting`, attribution `unexplained`, human_review item |

## Re-use and updates

To add a paper: put the file in the corpus, rerun prepare, write one more `cells_<DOC>.json` with the same plan, add
it to the affected comparability entries and claims, rerun finalize. Existing cells are untouched and re-verified.
To sample-check: open `comparison_matrix.csv`, pick rows, run `mdc_find.py --show DOC:pid` and compare the quote.

## Limits

Reading is done by the model; the scripts verify anchors and numbers but not semantic correctness (a quote can be
verbatim and still be the wrong value for the field). Tables extracted from PDFs lose cell structure. Unit
conversion is never automatic. Example: `examples/minimal/` (synthetic, labelled as example).

Maintenance: version 1.8.0 (2026-12; 1.8.0 lets condition-alignment see within-document-conflict and unclear values, clips long notes at word boundaries, warns when an exception is filed under the wrong document, and adds the explained-variant, no-inferred-condition and arms-first rules; 1.7.0 keeps the boundaries block under an evidence_and_boundaries-style contract key and adds arithmetic-tension warnings to prepare). Changes are listed in the SKILL.md title version.
