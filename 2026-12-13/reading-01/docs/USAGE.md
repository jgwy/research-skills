# Usage: literature-document-parsing

## Scope

Parses research-paper PDFs (born-digital or scanned) into a structure that later steps (translation, QA, knowledge
extraction) can use, and answers questions about the paper with page + block evidence. Tested on one-column
and two-column journal layouts, appendix tables, structured abstracts, a rasterised scan,
and a synthetic known-truth paper (`scripts/selftest.py`). Figures and equations are treated as structural elements
(position, caption, number, symbols), not interpreted scientifically.

## Requirements

Python 3.8+. Uses whatever is installed, best first:

| need | first choice | fallbacks |
|---|---|---|
| text layer with fonts, positions, sub/superscripts | PyMuPDF (`fitz`) `rawdict` | pdfplumber chars; poppler `pdftotext -bbox-layout` |
| ruled table grid | PyMuPDF `find_tables` | own alignment builder (always run; best by token coverage) |
| OCR for scans / garbled fonts | tesseract (eng+chi_sim if present) on 300-dpi renders, PIL autocontrast + sharpen | none: the page is reported as unreadable |
| independent coverage check | poppler `pdftotext -raw` | skipped (reported as null) |

Nothing is downloaded; no network is used.

## Commands

```bash
S=/skills/weekly-skill/scripts          # or the scripts/ dir next to this file
python3 $S/pa08_prepare.py --input /input --work /app/work --out /app/output   # case driver (step 1)
python3 $S/pa08_find.py grep "Table 2|ratio" ; python3 $S/pa08_find.py table T2   # lookups (step 2)
python3 $S/pa08_finalize.py --work /app/work --out /app/output                 # merge + verify (step 4)
python3 $S/docparse.py paper.pdf --out-dir out --work tmp [--ocr auto|force|off] [--pages 1-5]  # standalone
python3 $S/selftest.py --work /tmp/st                                           # known-truth self-test
```

`pa08_prepare.py` runs the parse in a detached worker and waits up to 45 s (each agent bash call is limited to
60 s); a long scan returns `PREPARE STILL RUNNING`, then `--wait` resumes.

## Inputs

- `/input/case.json` of any shape. Read: `case_id`, `task_instruction` (questions are detected from `?`/`？` sentences
  and numbered items), `output_contract` (its keys become the keys of `result.json`; `status` alternatives are read
  from the `a|b|c` string), any `{file, sha256}` objects (checked), any `questions`/`items` list.
- Every `*.pdf` under `/input` (recursively); if there is none, image files (png/jpg/tif) are wrapped into a PDF and
  OCR'd.

## Outputs (`/app/output`)

| file | content |
|---|---|
| `result.json` | `case_id`, `status`, `status_reason`, `result`, `claims`, `uncertainties` (+ any other contract key), `run_info` |
| `report.md` | human-readable: answers table, metadata, section tree, tables, figures, equations, per-page layout and quality, uncertainties |
| `evidence_map.csv` | one row per claim: kind, statement, verbatim evidence, source file, location (page, block id, bbox), basis |
| `parsed/<doc>.parsed.md` | the document in reading order as Markdown: headings by level, tables as Markdown grids, equations as `$$ ... $$ (n)`, captions in italics, footnotes/sidebar marked; every block ends with its anchor `[pN-bMM]` |
| `parsed/<doc>.structure.json` | everything: pages (size, columns, column ranges, figure regions, OCR, coverage), blocks (id, page, column, role, bbox, text, marked text, section), metadata, sections tree, tables (cells, spans, header rows, method, notes, warnings), figures, equations, references, headers/footers removed |
| `parsed/<doc>.blocks.csv` | block index: id, page, column (-1 = spans columns), role, section, bbox, source (text/ocr), text |
| `parsed/tables/<doc>_T<k>.csv` | one CSV per table (cell grid; continuation rows appended for cross-page tables) |

### Block roles

`title, authors, affiliation, front_matter, abstract, keywords, heading, paragraph, caption, table, equation,
footnote, reference, sidebar (narrow metadata column), margin_note (rotated side text), header, footer`.

### Text conventions

- `text` is verbatim (ligatures expanded, end-of-line hyphenation removed only for lowercase word continuations,
  soft hyphens dropped). `marked` adds `^{...}` for superscripts and `_{...}` for subscripts (from font flags, size and
  baseline offset). Symbol-font Greek letters and MathPi-style operator glyphs (¼ -> =, þ -> +, ð/Þ -> parentheses)
  are mapped and the equation is flagged for checking.
- Coordinates are PDF points, origin top-left, `[x0, y0, x1, y1]`.

### Status values

`answered` / `partial` / `insufficient_evidence` / `input_error` (or the alternatives given in the case contract):
see SKILL.md. `status_reason` explains the choice; `run_info.verification_failures` lists quote/number checks that
failed.

## answers.json (agent input to the finalizer)

```json
{"summary": "2-4 sentences",
 "answers": [{"question": "...", "answer": "...", "basis": "directly_readable|reasonable_inference|not_reported|undeterminable|conflict",
              "evidence": [{"block_id": "p4-b07 | T2 | Eq(3) | R12 | D2:p1-b03", "quote": "verbatim, <= 30 words"}]}],
 "table_fixes": [{"table": "T5", "cells": [["..."]], "reason": "row 3 columns swapped (checked against raw page 11)"}],
 "corrections": [{"locator": "p8-b03", "issue": "...", "corrected": "..."}],
 "uncertainties": [{"type": "not_reported", "item": "keywords", "detail": "no keywords line on page 1"}]}
```

`pa08_prepare.py` writes `answers.template.json` with the detected questions plus `[parse]` entries (`auto: true`)
pre-filled from the parse, each with verbatim evidence. The finalizer checks quotes (exact after whitespace,
hyphenation, ligature and sub/superscript normalisation; otherwise searched in all blocks and re-pointed), numbers in
non-auto answers against their evidence, and every token of a `table_fixes` grid against the table's page text.

## Error conventions

| condition | where it shows |
|---|---|
| declared file missing / sha256 mismatch | `uncertainties[type=input_error]`, status `input_error` |
| password-protected PDF | parse error, status `input_error` |
| page without text layer / garbled glyphs | page `note`, `ocr: true`, `uncertainties[type=ocr_page|garbled_text]` |
| tesseract missing | `uncertainties[type=unreadable_page]` |
| table without recoverable cells (image table) | table with 0 cells + warning |
| page layout analysis exception | page parsed in plain top-to-bottom order + warning (never lost) |
| low coverage vs pdftotext | `uncertainties[type=needs_human_review]` with missing words |

## Self-check before trusting a result

1. `coverage_vs_pdftotext` >= 0.95 on every page (lower usually = figure-internal labels, which are excluded on purpose).
2. Tables: `token_coverage` 1.0 and no warnings; otherwise compare with `pa08_find.py raw N`.
3. Headings: section numbers ascend and levels match numbering depth (`report.md` section tree).
4. `run_info.verification_failures` is empty.
